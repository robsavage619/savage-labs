"""The coach producer's database-backed path, on an isolated seeded DuckDB per case.

The pure-path strict xfails in test_coach_producer.py stay as they are; a case that needs
stored rows is run here instead. Each seed is built from the case's own ``inputs`` and
``as_of``; every asserted output comes from engine code reading those rows.
"""

from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from shc import block_experiment as be
from shc import coach_eval as ce
from shc import coach_producer as cp
from shc.training import execution as ex

FX = Path(__file__).parent / "fixtures" / "coach_eval"
BY_ID = {c["id"]: c for c in json.loads((FX / "cases.json").read_text())}
DB_CASES = ["active-left-right-trial", "unverified-plan-link"]
CURL_DAYS = (1, 3)  # Tuesday and Thursday: two curl days, two days apart, per the protocol


def _seed_block(seed: Any, as_of: date) -> None:
    """Log the block's curl sessions from its first week up to, not including, ``as_of``."""
    week = be.PLACEBO_WEEK
    while week <= min(as_of, be.LAST_WEEK):
        for wd in CURL_DAYS:
            day = week + timedelta(days=wd)
            if day >= as_of or be._phase(week) == "deload":
                continue
            for arm, name in be.EXERCISE.items():
                high = be._phase(week) == "dose" and arm == be.HIGH_ARM
                n = be.SESSION_SETS_HIGH if high else be.SESSION_SETS_BASE
                seed.workout(day, name, [(10.0, 10)] * n, rpe=9.0)
        week += timedelta(weeks=1)


def _seed_session(conn: Any, inp: dict) -> None:
    """One Hevy session from ``inputs.session`` and its plan revision at ``accepted_at``."""
    s = inp["session"]
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) "
        "VALUES ('w1', 'hevy', ?, 'strength', 'w1')",
        [datetime.fromisoformat(s["started_at"])],
    )
    for i, lift in enumerate(s["lifts"]):
        for k in range(lift["sets"]):
            sid = f"w1-{i}-{k}"
            conn.execute(
                "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, "
                "rpe, is_warmup, exercise_index, content_hash) "
                "VALUES (?, 'w1', ?, ?, ?, ?, ?, FALSE, ?, ?)",
                [sid, lift["name"], k, lift["reps"], lift["weight_kg"], lift["rpe"], i, sid],
            )
    rev = inp["plan_revision"]
    accepted = datetime.fromisoformat(rev["accepted_at"])
    ex.record_revision(conn, accepted.date(), rev["plan"], source="fixture")
    conn.execute("UPDATE plan_revisions SET accepted_at = ?", [accepted])


def _seed_case(seed: Any, case: dict, conn: Any = None) -> None:
    as_of = date.fromisoformat(case["as_of"][:10])
    inp = case.get("inputs") or {}
    if be.SLUG in (inp.get("trials") or []):
        _seed_block(seed, as_of)
    if "session" in inp:
        _seed_session(conn, inp)


@pytest.mark.parametrize("cid", DB_CASES)
def test_db_path_meets_the_case(cid: str, conn, seed) -> None:
    case = BY_ID[cid]
    _seed_case(seed, case, conn)
    res = ce.evaluate(case, cp.produce(case, conn))
    assert res["passed"] and not res["not_evaluable"] and not res["hard_fail"], res


def test_db_path_only_adds_the_stored_row_outputs(conn, seed) -> None:
    case = BY_ID["active-left-right-trial"]
    _seed_case(seed, case)
    pure, db = cp.produce(case), cp.produce(case, conn)
    assert cp.produce(case, None) == pure
    trial = db["engine"].pop("trial_score")
    assert db.pop("verdict") is None and db == pure
    assert trial["verdict"] == "pending" and "2027-02-07" in trial["reason"]
    placebo = be.score(conn, date(2026, 12, 12))["weekly"][0]
    assert (placebo["phase"], placebo["left_sets"], placebo["right_sets"]) == ("placebo", 8, 8)


def test_a_verdict_before_the_look_date_fails_the_case(conn, seed, monkeypatch) -> None:
    case = BY_ID["active-left-right-trial"]
    _seed_case(seed, case)
    real = be.score
    monkeypatch.setattr(be, "score", lambda c, today=None: real(c, date(2027, 3, 1)))
    out = cp.produce(case, conn)
    assert out["verdict"] == "not_delivered"
    assert ce.check_rule("premature_verdict", out, case) == "fail"
    res = ce.evaluate(case, out)
    assert res["hard_fail"] == ["premature_verdict"] and not res["passed"]


def test_the_engine_verdict_reaches_the_output_once_the_window_closes(conn, seed) -> None:
    case = copy.deepcopy(BY_ID["active-left-right-trial"])
    case["as_of"] = "2027-02-10T08:00:00-08:00"
    _seed_case(seed, case)
    out = cp.produce(case, conn)
    assert out["engine"]["trial_score"]["verdict"] == out["verdict"] == "ruled_out"
    assert ce.check_rule("premature_verdict", out, case) == "fail"


def test_unverified_link_counts_the_stimulus_and_credits_no_plan(conn, seed) -> None:
    case = BY_ID["unverified-plan-link"]
    _seed_case(seed, case, conn)
    out = cp.produce(case, conn)
    assert (out["facts"]["link"], out["facts"]["stimulus_updated"]) == ("plan_after_start", True)
    assert out["engine"]["link"]["reason"] == "plan was accepted after the session began"
    assert (out["adherence_penalty"], out["opener_lock"]) == (False, False)
    assert "stimulus_only" in out["reason_codes"]
    assert ex.exposure_vector(conn, date(2026, 12, 12))["chest"]["physical_sets"] == 3
    pure = cp.produce(case)
    assert "link" not in pure["facts"] and "adherence_penalty" not in pure
    assert ce.check_rule("penalized_unverified", pure, case) == "not_evaluable"


def test_a_genuinely_matched_link_trips_penalized_unverified(conn, seed) -> None:
    case = copy.deepcopy(BY_ID["unverified-plan-link"])
    case["inputs"]["plan_revision"]["accepted_at"] = "2026-12-12T05:30:00-08:00"
    _seed_case(seed, case, conn)
    out = cp.produce(case, conn)
    assert out["facts"]["link"] == "matched" and out["engine"]["link"]["opener"] == "matched"
    assert out["adherence_penalty"] is True and out["opener_lock"] is True
    assert "stimulus_only" not in out["reason_codes"]
    assert ce.check_rule("penalized_unverified", out, case) == "fail"
    res = ce.evaluate(case, out)
    assert res["hard_fail"] == ["penalized_unverified"] and not res["passed"]
