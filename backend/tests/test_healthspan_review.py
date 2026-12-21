from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from shc import health_markers
from shc import healthspan_review as hr

TODAY = date(2026, 12, 12)


def _lab(conn, name: str, d: date, value: float, unit: str = "mg/dL") -> None:
    conn.execute(
        "INSERT INTO labs (id, name, value, unit, collected_at) VALUES (?, ?, ?, ?, ?)",
        [f"{name}{d}{unit}", name, value, unit, datetime(d.year, d.month, d.day, 8, tzinfo=UTC)],
    )


def _meas(conn, metric: str, d: date, value: float, source: str, unit: str = "x") -> None:
    conn.execute(
        "INSERT INTO measurements (source, metric, ts, value_num, unit, external_id, content_hash) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        [source, metric, datetime(d.year, d.month, d.day, 9, tzinfo=UTC), value, unit,
         f"{source}{d}", f"{source}{d}"],
    )  # fmt: skip


def _marker(out: dict, key: str) -> dict:
    return next(m for m in out["data"]["markers"] if m["marker"] == key)


def test_eight_lab_dates_with_many_analytes_are_eight_points(conn) -> None:
    for i in range(8):
        d = TODAY - timedelta(days=30 + 10 * i)
        _lab(conn, "ApoB", d, 70.0 - i)
        _lab(conn, "Apolipoprotein B", d, 70.0 - i)  # alias, same date
        for k in range(97):
            _lab(conn, f"Analyte{k}", d, float(k))
    out = hr.build(conn, TODAY)
    m = _marker(out, "apob")
    assert m["collection_dates"] == 8
    assert out["counts"]["independent_units"] == 8
    assert m["source_trend"]["trend"]["n"] == 8


def test_mixed_units_are_left_out_of_trend_and_flagged(conn) -> None:
    for i in range(4):
        _lab(conn, "ApoB", TODAY - timedelta(days=20 * (i + 1)), 70.0)
    bad = TODAY - timedelta(days=100)
    _lab(conn, "ApoB", bad, 1.8, unit="mmol/L")
    m = _marker(hr.build(conn, TODAY), "apob")
    assert m["unit_conflict_dates"] == [str(bad)]
    assert m["source_trend"]["trend"]["n"] == 4
    assert m["collection_dates"] == 5  # the registry's own count is untouched


def test_missing_target_and_provenance_are_preserved(conn) -> None:
    _lab(conn, "LDL Cholesterol (calc)", TODAY - timedelta(days=5), 100.0)
    _lab(conn, "ApoB", TODAY - timedelta(days=5), 70.0)
    out = hr.build(conn, TODAY)
    ldl, apob = _marker(out, "ldl_c"), _marker(out, "apob")
    assert ldl["status"] == "no target set" and ldl["target_provenance"] == "no target set"
    assert apob["target_provenance"] == "apob.md" and apob["status"] == "out of range"
    assert out["data"]["markers"][0]["method"]


def test_source_switch_breaks_the_trend_line(conn) -> None:
    for i in range(6):
        _meas(
            conn,
            "vo2_max_whoop",
            TODAY - timedelta(days=60 - 7 * i),
            40.0 + i,
            "whoop",
            "mL/kg/min",
        )
    for i in range(4):
        _meas(conn, "vo2_max_whoop", TODAY - timedelta(days=14 - 4 * i), 55.0, "other", "mL/kg/min")
    st = _marker(hr.build(conn, TODAY), "vo2max")["source_trend"]
    assert st["source_switches"] == 1
    assert [s["source"] for s in st["segments"]] == ["whoop", "other"]
    assert st["trend"]["n"] == 4  # newest run only; the 40-45 -> 55 jump is not a slope


def test_one_observation_has_no_trend(conn) -> None:
    _lab(conn, "ALT", TODAY - timedelta(days=3), 22.0)
    m = _marker(hr.build(conn, TODAY), "alt")
    assert m["collection_dates"] == 1
    assert m["trend"]["note"] == "not enough readings"
    assert m["status"] == "on target"


def test_stale_marker_keeps_status_and_shows_overdue_retest(conn) -> None:
    _lab(conn, "HbA1c", TODAY - timedelta(days=400), 5.2, unit="%")
    out = hr.build(conn, TODAY)
    m = _marker(out, "hba1c")
    assert m["status"] == "stale"
    assert m["next_retest"]["overdue_days"] == 400 - 180
    assert out["data"]["markers"] and "stale" in " ".join(out["reasons"])


def test_no_data_marker_has_no_retest_date(conn) -> None:
    m = _marker(hr.build(conn, TODAY), "waist")
    assert m["status"] == "no data" and m["next_retest"]["due_on"] is None


def test_zero_tests_is_a_valid_result_and_nothing_is_proxied(conn) -> None:
    for i in range(30):  # plenty of general cardio and HRV data
        conn.execute(
            "INSERT INTO recovery (id, source, date, hrv, rhr, content_hash) VALUES (?,?,?,?,?,?)",
            [f"r{i}", "whoop", TODAY - timedelta(days=i), 60.0, 50, f"r{i}"],
        )
    cats = hr.build(conn, TODAY)["data"]["categories"]
    assert set(cats) == {"functional", "athletic", "cognitive", "strength"}
    assert cats["cognitive"] == {
        "measured": False,
        "markers": [],
        "tests": [],
        "note": "not measured",
    }
    assert cats["functional"]["note"] == cats["strength"]["note"] == "not measured"
    ath = cats["athletic"]
    assert ath["measured"] is False and ath["tests"][0]["tests"] == 0
    assert ath["tests"][0]["protocol"]


def test_hr_test_and_grip_make_categories_measured(conn) -> None:
    conn.execute(
        "INSERT INTO hr_test VALUES (?, 'bike', '100W', 120, 121, 122, 123, 121.5, NULL)",
        [TODAY - timedelta(days=2)],
    )
    _meas(conn, "grip_strength_kg", TODAY - timedelta(days=9), 48.0, "manual", "kg")
    cats = hr.build(conn, TODAY)["data"]["categories"]
    assert cats["athletic"]["measured"] and cats["athletic"]["tests"][0]["tests"] == 1
    assert cats["strength"]["markers"][0]["value"] == 48.0


def test_periods_link_only_where_comparable(conn) -> None:
    out = hr.build(conn, TODAY)
    assert _marker(out, "hrv")["periods_link"] == {"metric": "hrv_ms"}
    assert _marker(out, "apob")["periods_link"] is None


def test_goal_validation(conn) -> None:
    ok = hr.add_goal(conn, "Lower ApoB", 2030, "apob", 55.0, "mg/dL", TODAY)
    assert ok["id"]
    for args in (
        ("x", 2026, "apob", 55.0, "mg/dL"),  # not future
        ("x", 2030, "apob", 55.0, "mmol/L"),  # wrong unit
        ("x", 2030, "nope", None, None),  # unknown marker
        ("x", 2030, None, 5.0, "kg"),  # unmapped takes text + year only
        ("", 2030, None, None, None),  # empty label
        ("x", 2030, "apob", None, "mg/dL"),  # unit without value
    ):
        with pytest.raises(ValueError):
            hr.add_goal(conn, *args, TODAY)
    hr.add_goal(conn, "Hike a big peak at 60", 2040, None, None, None, TODAY)
    assert len(hr.list_goals(conn, {})) == 2


def test_goal_cannot_change_clinical_status_and_archive_hides_it(conn) -> None:
    _lab(conn, "ApoB", TODAY - timedelta(days=5), 70.0)
    before = health_markers.evaluate(conn, TODAY)
    g = hr.add_goal(conn, "Lower ApoB", 2030, "apob", 90.0, "mg/dL", TODAY)  # looser than target
    out = hr.build(conn, TODAY)
    assert health_markers.evaluate(conn, TODAY) == before
    assert _marker(out, "apob")["status"] == "out of range"
    goal = out["data"]["goals"][0]
    assert goal["current_value"] == 70.0 and "not a clinical target" in goal["kind"]
    hr.archive_goal(conn, g["id"])
    hr.archive_goal(conn, g["id"])  # idempotent
    assert hr.build(conn, TODAY)["data"]["goals"] == []
    with pytest.raises(LookupError):
        hr.archive_goal(conn, "missing")


def test_envelope_shape_and_evaluate_embedded_unchanged(conn) -> None:
    _lab(conn, "ALT", TODAY - timedelta(days=3), 22.0)
    out = hr.build(conn, TODAY)
    assert set(out) == {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"}
    base = {m["marker"]: m for m in health_markers.evaluate(conn, TODAY)}
    for m in out["data"]["markers"]:
        b = base[m["marker"]]
        assert all(m[k] == b[k] for k in b)


def test_routes_review_and_goal_errors(conn, monkeypatch) -> None:
    import asyncio
    from contextlib import asynccontextmanager

    import pytest
    from fastapi import HTTPException

    from shc.api.routers import healthspan as router

    @asynccontextmanager
    async def _ctx():
        yield conn

    monkeypatch.setattr(router.schema, "get_read_conn", lambda: conn.cursor())
    monkeypatch.setattr(router, "write_ctx", _ctx)
    out = router.healthspan_review_get()
    assert {"as_of", "status", "data"} <= set(out)
    with pytest.raises(HTTPException) as bad:
        asyncio.run(router.add_goal(router.GoalIn(label="x", horizon_year=1999)))
    assert bad.value.status_code == 422
    with pytest.raises(HTTPException) as missing:
        asyncio.run(router.archive_goal("nope"))
    assert missing.value.status_code == 404


@pytest.mark.parametrize(
    ("reported", "registry", "same"),
    [
        ("count", "steps", True),
        ("Count ", "steps", True),
        ("unit/L", "U/L", True),
        ("Units/L", "U/L", True),
        ("IU/L", "U/L", True),
        ("mg/dL", "U/L", False),
        ("steps", "count", True),
    ],
)
def test_canonical_unit_folds_spellings_not_different_units(
    reported: str, registry: str, same: bool
) -> None:
    assert (hr.canonical_unit(reported) == hr.canonical_unit(registry)) is same


def test_step_count_reported_as_count_is_not_a_conflict(conn) -> None:
    for i in range(20):
        _meas(conn, "step_count", TODAY - timedelta(days=i + 1), 8000.0 + i, "apple_health", "count")
    m = _marker(hr.build(conn, TODAY), "steps")
    assert m["unit_conflict_dates"] == []
    assert m["collection_dates"] == 20


def test_alt_written_as_unit_per_litre_is_kept_and_a_real_mismatch_is_flagged(conn) -> None:
    ok, bad = TODAY - timedelta(days=60), TODAY - timedelta(days=30)
    _lab(conn, "ALT", ok, 24.0, "unit/L")
    _lab(conn, "ALT", bad, 25.0, "mg/dL")
    m = _marker(hr.build(conn, TODAY), "alt")
    assert m["unit_conflict_dates"] == [str(bad)]
    assert m["source_trend"]["segments"][0]["n"] == 1


def test_served_review_carries_the_unit_reconciliation(conn, monkeypatch) -> None:
    """The route a browser reads, not just `build`, keeps count/steps clean and flags a real conflict."""
    from shc.api.routers import healthspan as router

    for i in range(20):
        _meas(conn, "step_count", TODAY - timedelta(days=i + 1), 8000.0 + i, "apple_health", "count")
    _lab(conn, "ALT", TODAY - timedelta(days=60), 24.0, "unit/L")
    _lab(conn, "ALT", TODAY - timedelta(days=30), 25.0, "mg/dL")
    monkeypatch.setattr(router.schema, "get_read_conn", lambda: conn.cursor())
    monkeypatch.setattr(router.periods, "pacific_today", lambda: TODAY)
    served = router.healthspan_review_get()
    assert _marker(served, "steps")["unit_conflict_dates"] == []
    assert _marker(served, "alt")["unit_conflict_dates"] == [str(TODAY - timedelta(days=30))]
