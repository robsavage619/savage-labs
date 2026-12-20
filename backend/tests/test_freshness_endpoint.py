from __future__ import annotations

from datetime import UTC, datetime, timedelta

import duckdb

from shc.api.routers.freshness import freshness

NOW = datetime(2026, 3, 1, 12, tzinfo=UTC)


def test_each_source_is_judged_against_its_own_cadence(conn: duckdb.DuckDBPyConnection) -> None:
    # WHOOP fresh, DUPR a month stale, stress never synced.
    conn.execute(
        "INSERT INTO oauth_state (source, last_sync_at) VALUES ('whoop', ?)",
        [NOW - timedelta(hours=2)],
    )
    # A failed DUPR login stamps oauth_state just now; only a real snapshot counts.
    conn.execute(
        "INSERT INTO oauth_state (source, last_sync_at, needs_reauth) VALUES ('dupr', ?, TRUE)",
        [NOW],
    )
    conn.execute(
        "INSERT INTO dupr_snapshots (date, doubles, synced_at) VALUES (?, 3.6, ?)",
        [(NOW - timedelta(days=30)).date(), NOW - timedelta(days=30)],
    )
    states = {s["key"]: s["state"] for s in freshness(conn, NOW)}
    assert states["whoop"] == "ok"
    assert states["dupr"] == "paused"  # waiting on a code, and still not hidden behind WHOOP
    assert states["stress"] == "never"


def test_apple_health_is_judged_by_arrival_not_by_its_day_start_stamp(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    # Yesterday's totals, stamped at midnight (~44 h before NOW), that arrived 3 h ago.
    conn.execute(
        "INSERT INTO measurements (source, metric, ts, value_num, external_id, content_hash, ingested_at) "
        "VALUES ('apple_health', 'step_count', ?, 9000, 'shortcut:step_count:x', 'h', ?)",
        [NOW - timedelta(hours=44), NOW - timedelta(hours=3)],
    )
    assert {s["key"]: s["state"] for s in freshness(conn, NOW)}["apple"] == "ok"

    conn.execute("UPDATE measurements SET ingested_at = ?", [NOW - timedelta(hours=40)])
    assert {s["key"]: s["state"] for s in freshness(conn, NOW)}["apple"] == "stale"


def test_a_missing_vault_is_reported_and_reaches_the_planner_context(
    conn: duckdb.DuckDBPyConnection, monkeypatch, tmp_path
) -> None:
    from shc.ai import vault
    from shc.config import settings

    monkeypatch.setattr(settings, "vault_path", tmp_path / "no-vault")
    monkeypatch.setattr(vault, "_get_index", lambda: None)
    row = next(s for s in freshness(conn, NOW) if s["key"] == "vault")
    assert row["state"] == "missing" and row["notes"] == 0
    assert vault.vault_context() == vault.VAULT_UNAVAILABLE_NOTICE


def test_the_vault_row_counts_notes_without_building_the_index(
    conn: duckdb.DuckDBPyConnection, monkeypatch, tmp_path
) -> None:
    from shc.ai import vault
    from shc.config import settings

    (tmp_path / "wiki").mkdir()
    for name in ("a.md", "b.md"):
        (tmp_path / "wiki" / name).write_text("# note\n")
    monkeypatch.setattr(settings, "vault_path", tmp_path)

    def _no_build():
        raise AssertionError("the freshness row built the vault index")

    monkeypatch.setattr(vault, "_get_index", _no_build)
    row = next(s for s in freshness(conn, NOW) if s["key"] == "vault")
    assert row["state"] == "ok" and row["notes"] == 2


def _dupr(conn: duckdb.DuckDBPyConnection, age_days: int) -> None:
    conn.execute(
        "INSERT INTO dupr_snapshots (date, doubles, synced_at) VALUES (?, 3.6, ?)",
        [(NOW - timedelta(days=age_days)).date(), NOW - timedelta(days=age_days)],
    )


def _dupr_row(conn: duckdb.DuckDBPyConnection) -> dict:
    return next(s for s in freshness(conn, NOW) if s["key"] == "dupr")


def test_dupr_stale_with_no_error_is_plain_stale(conn: duckdb.DuckDBPyConnection) -> None:
    _dupr(conn, 12)
    row = _dupr_row(conn)
    assert row["state"] == "stale" and "reason" not in row


def test_dupr_failed_scheduled_sync_is_failing_with_the_error(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    _dupr(conn, 12)
    conn.execute(
        "INSERT INTO oauth_state (source, last_error, last_error_at) VALUES ('dupr', 'HTTPStatusError: 503', ?)",
        [NOW - timedelta(hours=6)],
    )
    row = _dupr_row(conn)
    assert row["state"] == "failing" and "503" in row["reason"]
    assert row["last_at"] is not None  # the real last snapshot time is preserved


def test_dupr_error_older_than_the_last_snapshot_is_ignored(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    _dupr(conn, 1)
    conn.execute(
        "INSERT INTO oauth_state (source, last_error, last_error_at) VALUES ('dupr', 'old', ?)",
        [NOW - timedelta(days=5)],
    )
    assert _dupr_row(conn)["state"] == "ok"
