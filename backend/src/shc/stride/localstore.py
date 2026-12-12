"""Local STRIDE store: one SQLite file, one transaction per write.

Separate from ``shc.duckdb`` and from any live database. Holds only local work (captures,
overrides, drafts, view, checkpoints) as small JSON documents keyed by ``(kind, id)``. Every
document carries a revision that only goes up (a delete is a tombstone), so a stale writer is
detected by comparing the revision it last saw. ``txn`` commits before returning, so a caller
that reports success after leaving the block has the write on disk.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS docs (
    kind TEXT NOT NULL, id TEXT NOT NULL, rev INTEGER NOT NULL, body TEXT,
    PRIMARY KEY (kind, id)
);
CREATE TABLE IF NOT EXISTS idem (key TEXT PRIMARY KEY, record_id TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


class StoreError(Exception):
    """A write could not be made durable; nothing was changed."""


class Conflict(Exception):
    """The caller's revision is stale. ``current`` is what is stored now."""

    def __init__(self, kind: str, ident: str, current: Doc) -> None:
        super().__init__(f"{kind}:{ident} is at revision {current.rev}")
        self.kind, self.ident, self.current = kind, ident, current


@dataclass(frozen=True)
class Doc:
    """One stored document. ``body`` is ``None`` for a record that does not exist (or was removed)."""

    rev: int
    body: dict[str, Any] | None


class Txn:
    """Reads and writes inside one open transaction."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._c = conn

    def get(self, kind: str, ident: str) -> Doc:
        row = self._c.execute(
            "SELECT rev, body FROM docs WHERE kind=? AND id=?", (kind, ident)
        ).fetchone()
        if row is None:
            return Doc(0, None)
        return Doc(row[0], json.loads(row[1]) if row[1] is not None else None)

    def all(self, kind: str) -> dict[str, Doc]:
        rows = self._c.execute("SELECT id, rev, body FROM docs WHERE kind=?", (kind,)).fetchall()
        return {r[0]: Doc(r[1], json.loads(r[2])) for r in rows if r[2] is not None}

    def revs(self, kind: str) -> dict[str, int]:
        """Revision of every record of a kind, removed ones included (a client must echo these)."""
        rows = self._c.execute("SELECT id, rev FROM docs WHERE kind=?", (kind,)).fetchall()
        return {r[0]: r[1] for r in rows}

    def put(
        self, kind: str, ident: str, body: dict[str, Any] | None, expected: int | None = None
    ) -> Doc:
        """Write a document (``None`` removes it) and return its new revision.

        Raises:
            Conflict: ``expected`` is given and is not the stored revision.
        """
        cur = self.get(kind, ident)
        if expected is not None and expected != cur.rev:
            raise Conflict(kind, ident, cur)
        text = None if body is None else json.dumps(body, sort_keys=True)
        self._c.execute(
            "INSERT INTO docs (kind, id, rev, body) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(kind, id) DO UPDATE SET rev=excluded.rev, body=excluded.body",
            (kind, ident, cur.rev + 1, text),
        )
        return Doc(cur.rev + 1, body)

    def idem_get(self, key: str) -> str | None:
        row = self._c.execute("SELECT record_id FROM idem WHERE key=?", (key,)).fetchone()
        return None if row is None else str(row[0])

    def idem_put(self, key: str, record_id: str) -> None:
        self._c.execute("INSERT INTO idem (key, record_id) VALUES (?, ?)", (key, record_id))

    def meta_get(self, name: str) -> Any | None:
        row = self._c.execute("SELECT value FROM meta WHERE name=?", (name,)).fetchone()
        return None if row is None else json.loads(row[0])

    def meta_put(self, name: str, value: Any | None) -> None:
        if value is None:
            self._c.execute("DELETE FROM meta WHERE name=?", (name,))
            return
        self._c.execute(
            "INSERT INTO meta (name, value) VALUES (?, ?) "
            "ON CONFLICT(name) DO UPDATE SET value=excluded.value",
            (name, json.dumps(value, sort_keys=True)),
        )

    def bump(self) -> int:
        """Advance the store-wide revision (one tick per committed write)."""
        seq = int(self.meta_get("seq") or 0) + 1
        self.meta_put("seq", seq)
        return seq


class LocalStore:
    """SQLite-backed document store. Safe to share across request threads."""

    def __init__(self, path: Path | str, fault: Callable[[], None] | None = None) -> None:
        """``fault`` is a test seam called just before commit; raising there rolls the write back."""
        self.path = Path(path)
        self.fault = fault
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = self._connect()
            try:
                conn.executescript(_SCHEMA)
            finally:
                conn.close()
        except (sqlite3.Error, OSError) as exc:
            raise StoreError(
                "local storage could not be opened; the file was left untouched"
            ) from exc

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, isolation_level=None, timeout=5.0)
        conn.execute("PRAGMA synchronous=FULL")
        return conn

    @contextmanager
    def read(self) -> Iterator[Txn]:
        """Read-only view (no write lock, no fault seam)."""
        conn = self._connect()
        try:
            yield Txn(conn)
        finally:
            conn.close()

    @contextmanager
    def txn(self) -> Iterator[Txn]:
        """Run a write transaction; commit on exit, roll back and raise ``StoreError`` on failure."""
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield Txn(conn)
            if self.fault is not None:
                self.fault()
            conn.execute("COMMIT")
        except Conflict:
            self._rollback(conn)
            raise
        except (sqlite3.Error, OSError) as exc:
            self._rollback(conn)
            raise StoreError("the local write failed; nothing was saved") from exc
        except BaseException:
            self._rollback(conn)
            raise
        finally:
            conn.close()

    @staticmethod
    def _rollback(conn: sqlite3.Connection) -> None:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
