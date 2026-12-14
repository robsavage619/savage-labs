"""The coach producer's database-backed path, on an isolated seeded DuckDB per case.

The pure-path strict xfails in test_coach_producer.py stay as they are; a case that needs
stored rows is run here instead. Each seed is built from the case's own ``inputs`` and
``as_of``; every asserted output comes from engine code reading those rows.
"""

from __future__ import annotations

import copy
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest

from shc import block_experiment as be
from shc import coach_eval as ce
from shc import coach_producer as cp

FX = Path(__file__).parent / "fixtures" / "coach_eval"
BY_ID = {c["id"]: c for c in json.loads((FX / "cases.json").read_text())}
DB_CASES = ["active-left-right-trial"]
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


def _seed_case(seed: Any, case: dict) -> None:
    as_of = date.fromisoformat(case["as_of"][:10])
    if be.SLUG in ((case.get("inputs") or {}).get("trials") or []):
        _seed_block(seed, as_of)


@pytest.mark.parametrize("cid", DB_CASES)
def test_db_path_meets_the_case(cid: str, conn, seed) -> None:
    case = BY_ID[cid]
    _seed_case(seed, case)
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
