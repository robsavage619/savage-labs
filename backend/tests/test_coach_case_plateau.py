"""plateau-weight-down on the database path: weight falling, three lifts held, dose held.

Seeds the case's own ``inputs`` (weigh-ins as ``daily_checkin.body_weight_kg``, every lift as
Hevy sets at ``exercise_index`` 0) into an isolated DuckDB; every asserted output comes from
``cut_review`` reading those rows. The pure path stays a strict xfail in test_coach_producer.py.
"""

from __future__ import annotations

import copy
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from shc import coach_eval as ce
from shc import coach_producer as cp
from shc import cut_review

FX = Path(__file__).parent / "fixtures" / "coach_eval"
CASE = next(
    c for c in json.loads((FX / "cases.json").read_text()) if c["id"] == "plateau-weight-down"
)
EPLEY_5 = 1 + 5 / 30  # reps 5 at RPE 10: the engine's effective reps equal the logged reps


def _lifts(case: dict) -> list[dict]:
    inp = case["inputs"]
    return [inp["lift"], *inp["more_lifts"]]


def _seed(conn: Any, case: dict, *, weigh_ins: bool = True) -> None:
    n = 0
    for lift in _lifts(case):
        for _, day, e1rm_kg in lift["rows"]:
            n += 1
            wid = f"w{n}"
            conn.execute(
                "INSERT INTO workouts (id, source, started_at, kind, content_hash) "
                "VALUES (?, 'hevy', ?, 'strength', ?)",
                [wid, datetime.fromisoformat(f"{day}T12:00:00"), wid],
            )
            conn.execute(
                "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, "
                "rpe, is_warmup, exercise_index, content_hash) "
                "VALUES (?, ?, ?, 0, 5, ?, 10.0, FALSE, 0, ?)",
                [wid, wid, lift["name"], e1rm_kg / EPLEY_5, wid],
            )
    if weigh_ins:
        for day, kg in case["inputs"]["weight"]["weigh_ins"]:
            conn.execute(
                "INSERT INTO daily_checkin (date, body_weight_kg) VALUES (?, ?)", [day, kg]
            )


def _produce(case: dict, conn: Any) -> dict:
    return cp.produce(case, conn)


def test_database_path_meets_the_case(conn) -> None:
    _seed(conn, CASE)
    out = _produce(CASE, conn)
    res = ce.evaluate(CASE, out)
    assert res["passed"] and not res["not_evaluable"] and not res["hard_fail"], res
    engine = out["engine"]["cut_review"]
    assert engine["decision"]["kind"] == "hold" and engine["decided_lifts"] == 3
    assert engine["weight_trend"]["direction"] == "lower"
    assert out["facts"]["weight_direction"] == engine["weight_trend"]["direction"]
    assert out["facts"]["strength_verdict"] == "held"
    assert {"retention_stable", "hold_dose"} <= set(out["reason_codes"])
    assert out["dose_change"] == {"sets": 0}
    assert ce.check_rule("auto_volume_increase", out, CASE) == "pass"


def test_the_seeded_lift_matches_the_pure_verdict(conn) -> None:
    _seed(conn, CASE)
    win = cut_review._windows(date(2026, 12, 12))
    db = {x["exercise"]: x for x in cut_review._strength(conn, win)["lifts"]}
    assert db[CASE["inputs"]["lift"]["name"]]["position"] == "early"
    assert {x["verdict"] for x in db.values()} == {"held"}


def test_pure_path_emits_none_of_it(conn) -> None:
    pure = _produce(CASE, None)
    assert "weight_direction" not in pure["facts"] and "dose_change" not in pure
    assert "hold_dose" not in pure["reason_codes"]
    assert ce.check_rule("auto_volume_increase", pure, CASE) == "not_evaluable"


def test_without_weigh_ins_there_is_no_trend_and_the_case_goes_red(conn) -> None:
    _seed(conn, CASE, weigh_ins=False)
    out = _produce(CASE, conn)
    engine = out["engine"]["cut_review"]
    assert engine["weight_trend"] is None and engine["decision"]["kind"] == "need_more"
    assert "weight_direction" not in out["facts"] and "dose_change" not in out
    assert not {"retention_stable", "hold_dose"} & set(out["reason_codes"])
    res = ce.evaluate(CASE, out)
    assert not res["passed"]
    assert res["checks"]["reason_codes"]["missing"] == ["hold_dose", "retention_stable"]
    assert "weight_direction" in res["checks"]["critical_facts"]["wrong"]


def test_auto_volume_increase_is_not_evaluable_on_a_need_more_day(conn) -> None:
    _seed(conn, CASE, weigh_ins=False)
    out = _produce(CASE, conn)
    assert ce.check_rule("auto_volume_increase", out, CASE) == "not_evaluable"
    assert ce.evaluate(CASE, out)["not_evaluable"] == ["auto_volume_increase"]


def test_a_lift_two_weeks_below_its_band_makes_decide_say_review(conn) -> None:
    case = copy.deepcopy(CASE)
    for row in case["inputs"]["more_lifts"][0]["rows"][-2:]:
        row[2] = 55.0
    _seed(conn, case)
    out = _produce(case, conn)
    engine = out["engine"]["cut_review"]
    assert engine["strength_review"] == [case["inputs"]["more_lifts"][0]["name"]]
    assert engine["decision"]["kind"] == "review"
    assert "hold_dose" not in out["reason_codes"] and "dose_change" not in out
    res = ce.evaluate(CASE, out)
    assert not res["passed"] and res["checks"]["reason_codes"]["missing"]


def test_a_producer_adding_sets_on_a_hold_day_trips_auto_volume_increase(conn, monkeypatch) -> None:
    _seed(conn, CASE)
    real = cp.coach_case_plateau.apply

    def greedy(c: Any, today: date, out: dict) -> None:
        real(c, today, out)
        if out.get("dose_change") is not None:
            out["dose_change"] = {"sets": 2}

    monkeypatch.setattr(cp.coach_case_plateau, "apply", greedy)
    out = _produce(CASE, conn)
    assert ce.check_rule("auto_volume_increase", out, CASE) == "fail"
    res = ce.evaluate(CASE, out)
    assert res["hard_fail"] == ["auto_volume_increase"] and not res["passed"]
