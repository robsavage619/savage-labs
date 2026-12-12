"""Apple gait, stair and distance values land in the unit their metric name promises."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import duckdb
import pytest

from shc.api.routers import apple
from shc.ingest import apple_xml

MIGRATION = Path(apple_xml.__file__).parents[1] / "db" / "migrations" / "0137_apple_gait_units.sql"
TS = "2026-03-02 09:00:00 -0800"


def _patch(module, conn: duckdb.DuckDBPyConnection, monkeypatch) -> None:
    @asynccontextmanager
    async def _write_ctx():
        yield conn

    monkeypatch.setattr(module, "write_ctx", _write_ctx)


def _rec(rtype: str, unit: str, value: float, minute: int) -> str:
    ts = TS.replace("09:00", f"09:{minute:02d}")
    return f'<Record type="HKQuantityTypeIdentifier{rtype}" unit="{unit}" value="{value}" startDate="{ts}" endDate="{ts}"/>'


def _values(conn: duckdb.DuckDBPyConnection) -> dict[str, list[float]]:
    out: dict[str, list[float]] = {}
    for metric, v in conn.execute(
        "SELECT metric, value_num FROM measurements ORDER BY metric, ts"
    ).fetchall():
        out.setdefault(metric, []).append(v)
    return out


async def test_xml_converts_by_the_unit_apple_wrote(conn, monkeypatch, tmp_path: Path) -> None:
    _patch(apple_xml, conn, monkeypatch)
    recs = [
        _rec("WalkingSpeed", "mi/hr", 3.0, 0),
        _rec("WalkingSpeed", "km/hr", 4.5, 1),
        _rec("WalkingSpeed", "m/s", 1.2, 2),
        _rec("WalkingStepLength", "in", 28.0, 3),
        _rec("WalkingStepLength", "cm", 70.0, 4),
        _rec("StairAscentSpeed", "ft/s", 1.0, 5),
        _rec("DistanceWalkingRunning", "mi", 1.0, 6),
        _rec("WalkingDoubleSupportPercentage", "%", 0.3, 7),
        _rec("WalkingSpeed", "furlong/fortnight", 9.0, 8),
    ]
    xml = tmp_path / "export.xml"
    xml.write_text(f"<HealthData>{''.join(recs)}</HealthData>")

    counts = await apple_xml.ingest_export(xml)

    assert _values(conn) == {
        "distance_walking_km": [1.6093],
        "stair_ascent_speed_m_s": [0.3048],
        "walking_double_support_pct": [30.0],
        "walking_speed_m_s": [1.3411, 1.25, 1.2],
        "walking_step_length_m": [0.7112, 0.7],
    }
    assert counts["skipped_unit:walking_speed_m_s:furlong/fortnight"] == 1


async def test_shortcut_gait_percentages_arrive_as_percent(conn, monkeypatch) -> None:
    _patch(apple, conn, monkeypatch)
    await apple._store_shortcut(
        {
            "date": "2026-12-01",
            "metrics": {"walking_double_support_pct": 30.5, "walking_asymmetry_pct": 2.5},
        }
    )
    assert _values(conn) == {"walking_asymmetry_pct": [2.5], "walking_double_support_pct": [30.5]}


@pytest.mark.parametrize(
    "metric,ext,ts,raw,fixed",
    [
        ("walking_speed_m_s", "apple:x", "2025-05-01 09:00:00-07", 3.0, 1.3411),
        ("walking_step_length_m", "apple:x", "2025-05-01 09:00:00-07", 28.0, 0.7112),
        ("stair_descent_speed_m_s", "apple:x", "2025-05-01 09:00:00-07", 1.0, 0.3048),
        ("distance_walking_km", "apple:x", "2025-05-01 09:00:00-07", 1.0, 1.6093),
        ("walking_speed_m_s", "shortcut:x", "2026-11-20 00:00:00-08", 1.15, 1.15),
        ("walking_double_support_pct", "shortcut:x", "2026-11-20 00:00:00-08", 3063.0, 30.63),
        ("walking_asymmetry_pct", "shortcut:x", "2026-11-20 00:00:00-08", 267.0, 2.67),
        ("walking_double_support_pct", "shortcut:x", "2026-11-10 00:00:00-08", 30.15, 30.15),
        ("walking_double_support_pct", "shortcut:x", "2026-11-12 00:00:00-08", 30.412, 30.412),
        ("walking_asymmetry_pct", "shortcut:x", "2026-11-12 00:00:00-08", 1.222, 1.222),
        ("walking_asymmetry_pct", "shortcut:x", "2026-11-20 00:00:00-08", 0.0, 0.0),
        ("walking_double_support_pct", "apple:x", "2026-11-20 00:00:00-08", 30.0, 30.0),
    ],
)
def test_backfill_fixes_only_the_mislabeled_rows(conn, metric, ext, ts, raw, fixed) -> None:
    conn.execute(
        "INSERT INTO measurements (source, metric, ts, value_num, unit, external_id, content_hash) "
        "VALUES ('apple_health', ?, ?, ?, 'u', ?, 'h')",
        [metric, ts, raw, ext],
    )
    conn.execute(MIGRATION.read_text())
    assert conn.execute("SELECT value_num FROM measurements").fetchone()[0] == pytest.approx(
        fixed, abs=1e-4
    )
