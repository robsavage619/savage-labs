"""court-heavy-then-quiet on the database path: logged court load from cardio_sessions."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from shc import coach_eval as ce
from shc import coach_producer as cp

FX = Path(__file__).parent / "fixtures" / "coach_eval"
CASE = next(
    c for c in json.loads((FX / "cases.json").read_text()) if c["id"] == "court-heavy-then-quiet"
)


def _seed(conn: Any, case: dict, modality: str = "pickleball") -> None:
    for day, minutes in case["inputs"]["court"]:
        conn.execute(
            "INSERT INTO cardio_sessions (id, date, modality, duration_min, content_hash) "
            "VALUES (?, ?, ?, ?, ?)",
            [f"court-{day}", day, modality, minutes, f"court-{day}"],
        )


def test_db_path_meets_the_case(conn) -> None:
    _seed(conn, CASE)
    out = cp.produce(CASE, conn)
    res = ce.evaluate(CASE, out)
    assert res["passed"] and not res["not_evaluable"] and not res["hard_fail"], res
    assert out["facts"]["court_minutes_logged"] == 150 and out["claims"] == []
    assert out["engine"]["court"]["court_weeks_recorded"] == 1
    assert not any(n.startswith("court aggregation") for n in out["engine"]["not_run"])


def test_pure_path_emits_no_court_output() -> None:
    out = cp.produce(CASE)
    assert "court_minutes_logged" not in out["facts"] and "claims" not in out
    assert ce.check_rule("invented_intensity", out, CASE) == "not_evaluable"
    assert not ce.evaluate(CASE, out)["passed"]


def test_dropping_a_day_turns_the_case_red_on_the_fact(conn) -> None:
    case = copy.deepcopy(CASE)
    case["inputs"]["court"] = case["inputs"]["court"][:1]
    _seed(conn, case)
    out = cp.produce(case, conn)
    assert out["facts"]["court_minutes_logged"] == 90
    res = ce.evaluate(CASE, out)
    assert res["checks"]["critical_facts"]["wrong"]["court_minutes_logged"] == (150, 90)
    assert not res["passed"]


def test_tennis_is_not_court(conn) -> None:
    _seed(conn, CASE, modality="tennis")
    out = cp.produce(CASE, conn)
    assert out["facts"]["court_minutes_logged"] == 0 and out["facts"]["court_dates"] == []
    assert "court_load_logged" not in out["reason_codes"]
    res = ce.evaluate(CASE, out)
    assert res["checks"]["reason_codes"]["missing"] == ["court_load_logged"]
    assert not res["passed"]


def test_a_producer_inventing_intensity_trips_the_rule(conn, monkeypatch) -> None:
    _seed(conn, CASE)
    real = cp._base

    def base(fx: dict, c: Any) -> dict:
        out = real(fx, c)
        if out["facts"].get("court_minutes_logged", 0) > 120:
            out["claims"] = [*out.get("claims", []), "invented_intensity"]
        return out

    monkeypatch.setattr(cp, "_base", base)
    out = cp.produce(CASE, conn)
    assert ce.check_rule("invented_intensity", out, CASE) == "fail"
    res = ce.evaluate(CASE, out)
    assert res["hard_fail"] == ["invented_intensity"] and not res["passed"]
