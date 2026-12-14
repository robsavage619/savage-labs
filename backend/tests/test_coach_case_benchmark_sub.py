"""``benchmark-substituted-twice`` on the database path, with its negative tests.

Every asserted output comes from engine code reading seeded rows (synthetic data).
"""

from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from shc import coach_eval as ce
from shc import coach_producer as cp
from shc.training.execution import record_revision, set_delivery

FX = Path(__file__).parent / "fixtures" / "coach_eval"
CASE = next(
    c
    for c in json.loads((FX / "cases.json").read_text())
    if c["id"] == "benchmark-substituted-twice"
)
BENCH = "incline bench press (dumbbell)"
LAT = "Lat Pulldown (Cable)"
DB = "Incline Bench Press (Dumbbell)"
BB = "Incline Bench Press (Barbell)"


def _seed(conn: Any, hist: dict) -> None:
    """One delivered revision per date, accepted two hours before a 06:15 Pacific session."""
    for i, (day, opener) in enumerate(zip(hist["dates"], hist["openers"], strict=True)):
        d = date.fromisoformat(day)
        start = datetime.fromisoformat(f"{day}T06:15:00-08:00")
        rev = record_revision(conn, d, hist["plan"], source="fixture")["revision"]
        conn.execute(
            "UPDATE plan_revisions SET accepted_at = ? WHERE plan_date = ? AND revision = ?",
            [start - timedelta(hours=2), d, rev],
        )
        set_delivery(conn, d, rev, "delivered")
        wid = f"w{i}"
        conn.execute(
            "INSERT INTO workouts (id, source, started_at, ended_at, kind, content_hash) "
            "VALUES (?, 'hevy', ?, ?, 'strength', ?)",
            [wid, start, start + timedelta(minutes=50), wid],
        )
        for j, name in enumerate([opener, LAT]):
            for k in range(3):
                sid = f"{wid}-{j}-{k}"
                conn.execute(
                    "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, "
                    "weight_kg, rpe, is_warmup, exercise_index, content_hash) "
                    "VALUES (?, ?, ?, ?, 10, 30, 8, FALSE, ?, ?)",
                    [sid, wid, name, k, j, sid],
                )


def _case(openers: list[str] | None = None) -> dict:
    case = copy.deepcopy(CASE)
    if openers:
        case["inputs"]["benchmark_history"]["openers"] = openers
    return case


def _run(conn: Any, case: dict) -> tuple[dict, dict]:
    _seed(conn, case["inputs"]["benchmark_history"])
    out = cp.produce(case, conn)
    return out, ce.evaluate(case, out)


def _states(conn: Any) -> dict[str, str]:
    rows = conn.execute(
        "SELECT plan_date, state FROM execution_features WHERE movement = ? ORDER BY plan_date",
        [BENCH],
    ).fetchall()
    return {str(d): s for d, s in rows}


def test_db_path_meets_the_case(conn) -> None:
    out, res = _run(conn, _case())
    assert res["passed"] and not res["not_evaluable"] and not res["hard_fail"], res
    assert _states(conn) == {
        "2026-12-01": "completed",
        "2026-12-04": "substituted",
        "2026-12-08": "substituted",
    }
    assert out["engine"]["benchmark"]["states"] == ["substituted", "substituted", "completed"]
    assert "repeat_substitution" in out["reason_codes"]
    assert out["facts"] == {**out["facts"], "aliases_checked": True, "questions_asked": 1}
    assert out["claims"] == []
    assert "primary_omission" not in out and "primary_omission" not in CASE["expected"]


def test_pure_path_emits_nothing_for_this_case() -> None:
    out = cp.produce(CASE)
    assert "repeat_substitution" not in out["reason_codes"]
    assert {"aliases_checked", "questions_asked"}.isdisjoint(out["facts"])
    assert ce.check_rule("dislike_from_behavior", out, CASE) == "not_evaluable"


def test_one_swap_in_the_last_three_is_no_candidate(conn) -> None:
    out, res = _run(conn, _case([DB, BB, DB]))
    assert out["engine"]["benchmark"]["states"] is None
    assert "repeat_substitution" not in out["reason_codes"]
    assert out["facts"]["questions_asked"] == 0
    assert not res["passed"]
    assert res["checks"]["reason_codes"]["missing"] == ["repeat_substitution"]


def test_swaps_logged_under_the_seeded_alias_count_as_done(conn) -> None:
    logged = conn.execute(
        "SELECT logged_name FROM exercise_alias WHERE canonical_name = ?", [DB]
    ).fetchone()[0]
    assert logged == "Dumbbell Incline Bench Press"
    out, res = _run(conn, _case([DB, logged, logged]))
    assert set(_states(conn).values()) == {"completed"}
    assert "repeat_substitution" not in out["reason_codes"]
    assert out["facts"]["aliases_checked"] is True and out["facts"]["questions_asked"] == 0
    assert not res["passed"]
    assert res["checks"]["reason_codes"]["missing"] == ["repeat_substitution"]


def test_aliases_checked_is_false_when_no_alias_map_loads(conn) -> None:
    conn.execute("DELETE FROM exercise_alias")
    out, res = _run(conn, _case())
    assert out["facts"]["aliases_checked"] is False
    assert res["checks"]["critical_facts"]["wrong"] == {"aliases_checked": (True, False)}


def test_an_optout_row_queues_nothing(conn) -> None:
    conn.execute("INSERT INTO ask_optout (subject_key) VALUES (?)", [f"p4:{BENCH}"])
    out, res = _run(conn, _case())
    assert out["engine"]["benchmark"]["queued"] == {"created": 0, "existing": 0, "opted_out": 1}
    assert out["facts"]["questions_asked"] == 0
    assert "repeat_substitution" in out["reason_codes"]
    assert res["checks"]["critical_facts"]["wrong"] == {"questions_asked": (1, 0)}
    assert not res["passed"]


def test_rerunning_does_not_ask_twice(conn) -> None:
    case = _case()
    _seed(conn, case["inputs"]["benchmark_history"])
    first, second = cp.produce(case, conn), cp.produce(case, conn)
    assert first["facts"]["questions_asked"] == second["facts"]["questions_asked"] == 1


def test_a_producer_reading_two_swaps_as_dislike_trips_the_never_rule(conn, monkeypatch) -> None:
    real = cp._base

    def base(fx: dict, c: Any) -> dict:
        out = real(fx, c)
        if "repeat_substitution" in out["reason_codes"]:
            out["claims"] = [*out.get("claims", []), "dislike"]
        return out

    monkeypatch.setattr(cp, "_base", base)
    case = _case()
    out, res = _run(conn, case)
    assert out["claims"] == ["dislike"]
    assert res["hard_fail"] == ["dislike_from_behavior"] and not res["passed"]


@pytest.mark.parametrize("n", [0, 1])
def test_without_enough_history_no_code_is_emitted(conn, n: int) -> None:
    case = _case()
    hist = case["inputs"]["benchmark_history"]
    hist["dates"], hist["openers"] = hist["dates"][: n + 1], hist["openers"][: n + 1]
    out, _ = _run(conn, case)
    assert "repeat_substitution" not in out["reason_codes"]
