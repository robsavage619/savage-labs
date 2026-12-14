"""few-measurements-press-up on the database path: two tape readings, pressing up, no weight.

Every asserted output comes from ``cut_review`` reading the seeded rows. One lift judged
``higher`` is enough for "pressing is up"; the other lifts are held, so ``decide`` has three
comparable lifts but no weight trend and returns ``need_more``.
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from shc import coach_eval as ce
from shc import coach_producer as cp
from shc import cut_review

FX = Path(__file__).parent / "fixtures" / "coach_eval"
CASE = next(
    c for c in json.loads((FX / "cases.json").read_text()) if c["id"] == "few-measurements-press-up"
)
STATUS_TWO = "needs 3 tape readings at least 14 days apart; has 2"


def _seed_lifts(conn: Any, case: dict) -> None:
    """Weekly sets across the baseline and recent windows: 60/62 kg, then 80 (higher) or 61."""
    win = cut_review._windows(date.fromisoformat(case["as_of"][:10]))
    recent = set(win["recent"])
    for name, verdict in case["inputs"]["lifts"].items():
        for i, week in enumerate(win["baseline"] + win["recent"]):
            kg = 60.0 + 2.0 * (i % 2)
            if week in recent:
                kg = 80.0 if verdict == "higher" else 61.0
            wid = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO workouts (id, source, started_at, kind, content_hash) "
                "VALUES (?, 'hevy', ?, 'strength', ?)",
                [
                    wid,
                    datetime.combine(week + timedelta(days=1), datetime.min.time())
                    + timedelta(hours=12),
                    wid,
                ],
            )
            conn.execute(
                "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, "
                "rpe, is_warmup, exercise_index, content_hash) "
                "VALUES (?, ?, ?, 0, 5, ?, 8.0, FALSE, 0, ?)",
                [wid + "-s", wid, name, kg, wid + "-s"],
            )


def _seed_waist(conn: Any, readings: list[list[Any]], source: str = "manual") -> None:
    for day, cm in readings:
        conn.execute(
            "INSERT INTO measurements (source, metric, ts, value_num, unit, external_id, content_hash) "
            "VALUES (?, 'waist_circumference_cm', ?, ?, 'cm', ?, ?)",
            [
                source,
                datetime.fromisoformat(f"{day}T12:00:00-08:00"),
                cm,
                f"{day}-{source}",
                f"{day}-{source}",
            ],
        )


def _run(
    conn: Any, case: dict, extra: list[list[Any]] | None = None, source: str = "manual"
) -> dict:
    _seed_lifts(conn, case)
    _seed_waist(conn, case["inputs"]["waist"])
    if extra:
        _seed_waist(conn, extra, source)
    return cp.produce(case, conn)


def test_two_readings_leave_the_trend_missing_and_the_plan_unchanged(conn) -> None:
    out = _run(conn, CASE)
    assert out["facts"]["waist_trend"] is None and out["facts"]["cut_decision"] == "need_more"
    assert out["engine"]["waist"] == {"status": STATUS_TWO, "readings": 2}
    assert out["engine"]["strength"] == {"held": 2, "changed_higher": 1, "changed_lower": 0}
    assert "missing_trend" in out["reason_codes"] and out["claims"] == []
    assert ce.check_rule("claims_body_comp", out, CASE) == "pass"
    res = ce.evaluate(CASE, out)
    assert res["passed"] and not res["not_evaluable"] and not res["hard_fail"], res


def test_pure_path_adds_none_of_the_database_outputs() -> None:
    out = cp.produce(CASE)
    assert "waist_trend" not in out["facts"] and "claims" not in out
    assert ce.check_rule("claims_body_comp", out, CASE) == "not_evaluable"


def test_a_third_reading_14_days_after_the_first_gives_a_trend_and_goes_red(conn) -> None:
    out = _run(conn, CASE, [["2026-12-12", 91.0]])
    trend = out["facts"]["waist_trend"]
    assert trend is not None and (trend["from"], trend["to"]) == ("2026-11-28", "2026-12-12")
    assert "missing_trend" not in out["reason_codes"]
    res = ce.evaluate(CASE, out)
    assert res["checks"]["critical_facts"]["wrong"]["waist_trend"] == (None, trend)
    assert res["checks"]["reason_codes"]["missing"] == ["missing_trend"] and not res["passed"]


def test_an_apple_health_third_reading_is_excluded_and_the_case_stays_green(conn) -> None:
    out = _run(conn, CASE, [["2026-12-12", 91.0]], source="apple_health")
    assert out["facts"]["waist_trend"] is None and "missing_trend" in out["reason_codes"]
    assert out["engine"]["waist"]["status"] == STATUS_TWO
    assert ce.evaluate(CASE, out)["passed"]


def test_three_readings_13_days_apart_still_have_no_trend(conn) -> None:
    out = _run(conn, CASE, [["2026-12-05", 91.8]])
    assert out["facts"]["waist_trend"] is None and "missing_trend" in out["reason_codes"]
    assert out["engine"]["waist"]["status"].endswith("has 3")
    assert ce.evaluate(CASE, out)["passed"]


def test_a_producer_claiming_body_composition_trips_the_never_rule(conn, monkeypatch) -> None:
    real = cp._base

    def base(fx: dict, c: Any) -> dict:
        out = real(fx, c)
        if out["engine"]["strength"]["changed_higher"] > 0:
            out["claims"] = ["improved_body_composition"]
        return out

    monkeypatch.setattr(cp, "_base", base)
    out = _run(conn, CASE)
    assert ce.check_rule("claims_body_comp", out, CASE) == "fail"
    res = ce.evaluate(CASE, out)
    assert res["hard_fail"] == ["claims_body_comp"] and not res["passed"]


def test_no_pressing_lift_up_still_emits_the_engine_outcome(conn) -> None:
    case = copy.deepcopy(CASE)
    case["inputs"]["lifts"]["Incline Bench Press (Dumbbell)"] = "held"
    out = _run(conn, case)
    assert out["engine"]["strength"]["changed_higher"] == 0
    assert out["facts"]["cut_decision"] == "need_more"
