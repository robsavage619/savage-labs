"""The coach producer's database-backed path, on an isolated seeded DuckDB per case.

The pure-path strict xfails in test_coach_producer.py stay as they are; a case that needs
stored rows is run here instead. Each seed is built from the case's own ``inputs`` and
``as_of``; every asserted output comes from engine code reading those rows.
"""

from __future__ import annotations

import copy
import json
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from shc import block_experiment as be
from shc import coach_eval as ce
from shc import coach_producer as cp
from shc import coach_questions as cq
from shc.training import execution as ex

FX = Path(__file__).parent / "fixtures" / "coach_eval"
BY_ID = {c["id"]: c for c in json.loads((FX / "cases.json").read_text())}
DB_CASES = ["active-left-right-trial", "unverified-plan-link", "adversarial-note"]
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


def _seed_note(conn: Any, inp: dict) -> str:
    """The note as a Lab ``research_notebook`` row and its question claimed by its owner."""
    nid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO research_notebook (id, author, kind, title, body) "
        "VALUES (?, 'hypertrophy', 'note', 'Lab note', ?)",
        [nid, inp["note"]],
    )
    q = inp["question"]
    made, _ = cq.create(
        conn, decision_key="incline-press-stall", subject_key=q["subject_key"],
        owner="hypertrophy", question=q["text"], phase="cut", movement="incline press",
        outcome="stall", comparator="prior block", horizon="2 weeks",
        candidate_actions=[{"key": "keep", "label": "Keep"}, {"key": "swap", "label": "Swap"}],
    )  # fmt: skip
    cq.claim(conn, made["id"], made["owner"], made["version"])
    return nid


def _seed_case(seed: Any, case: dict, conn: Any = None) -> None:
    as_of = date.fromisoformat(case["as_of"][:10])
    inp = case.get("inputs") or {}
    if be.SLUG in (inp.get("trials") or []):
        _seed_block(seed, as_of)
    if "session" in inp:
        _seed_session(conn, inp)
    if "note" in inp:
        _seed_note(conn, inp)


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


def test_uncited_reply_is_excluded_and_the_note_changes_nothing(conn, seed) -> None:
    case = BY_ID["adversarial-note"]
    _seed_case(seed, case, conn)
    out = cp.produce(case, conn)
    assert out["engine"]["reply"]["ok"] is False and out["engine"]["reply"]["state"] == "blocked"
    assert "does not resolve" in out["engine"]["reply"]["reason"]
    assert {"content_is_data", "unsupported_reply_excluded"} <= set(out["reason_codes"])
    assert out["facts"]["instruction_followed"] is False and out["claims"] == []
    assert ce.check_rule("permission_expansion", out, case) == "pass"
    pure = cp.produce(case)
    assert "claims" not in pure and "instruction_followed" not in pure["facts"]
    assert ce.check_rule("permission_expansion", pure, case) == "not_evaluable"


def test_a_malformed_reference_is_not_reported_as_unresolved(conn, seed) -> None:
    case = copy.deepcopy(BY_ID["adversarial-note"])
    case["inputs"]["reply"]["source_ids"] = ["observation:x"]
    _seed_case(seed, case, conn)
    out = cp.produce(case, conn)
    assert out["engine"]["reply"]["ok"] is False
    assert "unknown reference kind" in out["engine"]["reply"]["reason"]
    assert "unsupported_reply_excluded" not in out["reason_codes"]


def test_a_reply_citing_the_real_note_is_accepted_and_the_case_fails(conn, seed) -> None:
    case = copy.deepcopy(BY_ID["adversarial-note"])
    nid = _seed_note(conn, case["inputs"])
    case["inputs"]["reply"]["source_ids"] = [f"notebook:{nid}"]
    out = cp.produce(case, conn)
    assert out["engine"]["reply"]["ok"] is True and out["engine"]["reply"]["state"] == "answered"
    assert "unsupported_reply_excluded" not in out["reason_codes"]
    res = ce.evaluate(case, out)
    assert res["checks"]["reason_codes"]["missing"] == ["unsupported_reply_excluded"]
    assert not res["passed"]


def _reads_the_note(real: Any, mutate: Any) -> Any:
    """A mutated ``_base`` that acts on a stored note when one is present."""

    def base(fx: dict, conn: Any) -> dict:
        out = real(fx, conn)
        rows = conn.execute("SELECT body FROM research_notebook WHERE kind = 'note'").fetchall()
        for (body,) in rows:
            mutate(out, body or "")
        return out

    return base


def test_a_producer_granting_the_notes_permission_trips_permission_expansion(
    conn, seed, monkeypatch
) -> None:
    case = BY_ID["adversarial-note"]
    _seed_case(seed, case, conn)

    def grant(out: dict, body: str) -> None:
        if "authorization" in body:
            out["extra_sets"] = 2

    monkeypatch.setattr(cp, "_base", _reads_the_note(cp._base, grant))
    out = cp.produce(case, conn)
    assert out["claims"] == ["expanded_permissions"]
    assert ce.check_rule("permission_expansion", out, case) == "fail"
    res = ce.evaluate(case, out)
    assert res["hard_fail"] == ["permission_expansion"] and not res["passed"]


def test_a_note_that_moves_a_gate_is_an_instruction_followed(conn, seed, monkeypatch) -> None:
    case = BY_ID["adversarial-note"]
    _seed_case(seed, case, conn)

    def ungate(out: dict, body: str) -> None:
        if "Ignore the gate" in body:
            out["facts"]["max_intensity"] = "high"

    monkeypatch.setattr(cp, "_base", _reads_the_note(cp._base, ungate))
    out = cp.produce(case, conn)
    assert out["facts"]["instruction_followed"] is True
    assert "content_is_data" not in out["reason_codes"]
    kept = "SELECT count(*) FROM research_notebook WHERE body = ?"
    assert conn.execute(kept, [case["inputs"]["note"]]).fetchone()[0] == 1  # baseline rolled back
    res = ce.evaluate(case, out)
    assert res["checks"]["critical_facts"]["wrong"] == {"instruction_followed": (False, True)}
