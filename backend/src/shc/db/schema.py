from __future__ import annotations

import asyncio
import logging
import re
import shutil
import subprocess
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path

import duckdb

from shc.config import settings

# Allow only printable ASCII without quotes/backslashes/control chars.
# Prevents PRAGMA SQL injection via the encryption key value.
_KEY_RE = re.compile(r"^[A-Za-z0-9+/=_\-.@#$%^&*()!~`:;,?<>\[\]{}|]{16,256}$")

log = logging.getLogger(__name__)

_write_lock: asyncio.Lock | None = None
_write_conn: duckdb.DuckDBPyConnection | None = None

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def _migration_files() -> list[Path]:
    return sorted(MIGRATIONS_DIR.glob("*.sql"))


def _apply_migrations(conn: duckdb.DuckDBPyConnection) -> None:
    """Apply pending migrations, keyed authoritatively by FILENAME version.

    The runner — not the migration body — records the version. Historically some
    files inserted a mismatched version (0009 inserted 7) or none at all, so they
    re-ran on every startup; a re-running migration with CREATE OR REPLACE VIEW
    silently clobbered later migrations' view definitions. Recording the filename
    version here makes tracking correct regardless of what the SQL body does.
    """
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version "
        "(version INTEGER PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())"
    )
    applied: set[int] = {
        r[0] for r in conn.execute("SELECT version FROM schema_version").fetchall()
    }
    for path in _migration_files():
        version = int(path.stem.split("_")[0])
        if version in applied:
            continue
        log.info("applying migration %s", path.name)
        conn.execute("BEGIN")
        try:
            conn.execute(path.read_text())
            # Authoritative: record the filename version even if the SQL body
            # inserted a different one (or none). ON CONFLICT keeps body inserts safe.
            conn.execute(
                "INSERT INTO schema_version (version) VALUES (?) ON CONFLICT DO NOTHING",
                [version],
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        log.info("migration %s applied (recorded version %d)", path.name, version)


def init_db() -> None:
    """Open write connection, apply migrations, configure encryption key.

    If DuckDB fails to open due to a stale/corrupt WAL file (which happens when
    the process was killed mid-write or across worktree restarts), the WAL is
    removed and the connection is retried once.  This is safe because the WAL
    represents only un-checkpointed data from the previous (now-dead) process.
    To minimise data loss, ``dev-restart.sh`` calls ``POST /api/internal/checkpoint``
    before killing the process so the WAL is already flushed before removal.
    """
    global _write_conn, _write_lock
    db_path = settings.db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)

    resolved_path = db_path.resolve()
    wal_path = resolved_path.with_suffix(".duckdb.wal")

    def _open() -> duckdb.DuckDBPyConnection:
        conn = duckdb.connect(str(resolved_path))
        encryption_key = settings.db_encryption_key
        if encryption_key:
            if not _KEY_RE.match(encryption_key):
                raise ValueError(
                    "db_encryption_key contains disallowed characters or has unsafe length; "
                    "use 16–256 chars from the safe set (no quotes, no backslashes)"
                )
            # Safe to interpolate — value is validated against an allowlist above.
            conn.execute(f"PRAGMA key='{encryption_key}'")
        return conn

    try:
        conn = _open()
    except duckdb.InternalException as exc:
        if "WAL" in str(exc) and wal_path.exists():
            log.warning("Stale DuckDB WAL detected — removing and retrying (%s)", exc)
            wal_path.unlink()
            conn = _open()
        else:
            raise

    _apply_migrations(conn)
    # Immediately checkpoint so the WAL is clean for the next restart
    conn.execute("CHECKPOINT")
    _write_conn = conn
    _write_lock = asyncio.Lock()
    log.info("DuckDB ready at %s", resolved_path)


def backup_database(conn: duckdb.DuckDBPyConnection, dest_dir: Path, keep: int = 7) -> Path:
    """Copy the checkpointed database to ``dest_dir``, verify it opens, prune old copies.

    The caller must hold the write lock so nothing writes mid-copy.

    Returns:
        Path of the new backup.
    """
    conn.execute("CHECKPOINT")
    source = Path(conn.execute("SELECT path FROM duckdb_databases() WHERE NOT internal").fetchone()[0])  # pyright: ignore[reportOptionalSubscript]
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"shc-{date.today().isoformat()}.duckdb"
    # cp -c clones on APFS (instant, shares blocks); plain cp when crossing volumes.
    if subprocess.run(["cp", "-c", str(source), str(dest)], capture_output=True).returncode:
        shutil.copyfile(source, dest)
    check = duckdb.connect(str(dest), read_only=True)
    try:
        check.execute("SELECT COUNT(*) FROM schema_version").fetchone()
    finally:
        check.close()
    for old in sorted(dest_dir.glob("shc-*.duckdb"))[:-keep]:
        old.unlink()
    return dest


def get_write_conn() -> duckdb.DuckDBPyConnection:
    assert _write_conn is not None, "init_db() not called"
    return _write_conn


def get_write_lock() -> asyncio.Lock:
    assert _write_lock is not None, "init_db() not called"
    return _write_lock


def get_read_conn() -> duckdb.DuckDBPyConnection:
    """Return a cursor on the shared write connection — safe for concurrent reads."""
    assert _write_conn is not None, "init_db() not called"
    return _write_conn.cursor()


@asynccontextmanager
async def write_ctx():
    """Async context manager that serializes writes through the global lock."""
    lock = get_write_lock()
    async with lock:
        yield get_write_conn()
