"""Scientific Adversary: planted leaks, fragile effects, reruns, skips, retirement."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, date, datetime, timedelta

import duckdb
import numpy as np
import pytest

from shc import block_experiment, research
from shc import research_challenges as rc

TODAY = date(2026, 12, 14)
DAYS = [TODAY - timedelta(days=k) for k in range(150, 0, -1)]
SPEC = {
    "exposure": {"feature": "sleep_hours", "a": {"max": 6.5}, "b": {"min": 6.5}},
    "outcome": "lnhrv_dev_pct",
    "min_effect": 0.5,
    "expected_sign": "+",
    "lag": 1,
}


def _series(effect: float = 3.0, outlier_month: int | None = None, lift_days: int | None = None):
    rng = np.random.RandomState(7)
    arm = rng.randint(0, 2, len(DAYS))
    x = {d: 5.0 if a == 0 else 8.0 for d, a in zip(DAYS, arm, strict=True)}
    y = {}
    for d, a in zip(DAYS, arm, strict=True):
        v = float(rng.normal(0, 1)) + effect * a
        if outlier_month is not None and d.month == outlier_month and a == 1:
            v += 20.0
        y[d + timedelta(days=1)] = v
    lift = {d: float(rng.randint(0, 2)) for d in DAYS}
    if lift_days is not None:
        lift = {d: (1.0 if i < lift_days else 0.0) for i, d in enumerate(DAYS)}
    return {"sleep_hours": x, "lnhrv_dev_pct": y, "working_sets": lift}


@pytest.fixture
def patch(monkeypatch: pytest.MonkeyPatch):
    def apply(data: dict[str, dict[date, float]]) -> None:
        monkeypatch.setattr(research, "series", lambda c, n: data.get(n, {}))

    return apply


def _hyp(conn, spec: dict, status: str = "active", slug: str = "q") -> str:
    hid = f"h-{slug}"
    conn.execute(
        "INSERT INTO research_hypotheses (id, slug, question, spec, spec_hash, author, status, created_at) "
        "VALUES (?, ?, 'q?', ?, ?, 'analyst', ?, ?)",
        [
            hid,
            slug,
            json.dumps(spec, sort_keys=True),
            rc.spec_hash(spec),
            status,
            datetime(2026, 9, 1, tzinfo=UTC),
        ],
    )
    return hid


def _result(
    conn, hid: str, verdict: str = "supported", look: bool = False, effect: float = 3.0
) -> str:
    rid = str(uuid.uuid4())
    power = json.dumps({"look": {"per_arm": 30}}) if look else None
    conn.execute(
        "INSERT INTO research_results (id, hypothesis_id, run_at, n_a, n_b, effect, ci_low, ci_high, "
        "verdict, power) VALUES (?, ?, ?, 70, 70, ?, 2.0, 4.0, ?, ?)",
        [rid, hid, datetime(2026, 12, 13, tzinfo=UTC), effect, verdict, power],
    )
    return rid


def _check(rep: dict, check_id: str) -> dict:
    return next(c for c in rep["data"]["checks"] if c["check_id"] == check_id)


def test_fit_matches_the_estimator(conn, patch) -> None:
    data = _series()
    patch(data)
    est = research.estimate(conn, SPEC, today=TODAY)
    mine = rc.fit(rc.design_rows(rc._load_raw(conn, SPEC, TODAY), SPEC, TODAY), SPEC)
    assert (mine["n_a"], mine["n_b"]) == (est["n_a"], est["n_b"])
    assert mine["effect"] == est["effect"] and mine["ci_low"] == est["ci_low"]


def test_planted_future_predictor_is_invalid(conn, patch) -> None:
    data = _series()
    # exposure on day d is the outcome of day d+1 itself: knowledge from the future
    data["sleep_hours"] = {d - timedelta(days=1): v for d, v in data["lnhrv_dev_pct"].items()}
    patch(data)
    hid = _hyp(conn, SPEC)
    _result(conn, hid)
    rep = rc.build(conn, "q", TODAY)
    assert _check(rep, "temporal_order")["status"] == "invalid"
    assert rep["data"]["label"] == "invalid"


def test_timing_and_overlap_rules() -> None:
    day_to_day = rc.check_timing(SPEC | {"lag": 0}, "day", "day", {})
    assert day_to_day["status"] == "invalid"
    assert rc.check_timing(SPEC | {"lag": 0}, "morning", "day", {})["status"] == "pass"
    assert rc.check_overlap(SPEC | {"outcome": "lnhrv_7d_pct"})["status"] == "invalid"
    assert rc.check_overlap(SPEC | {"outcome": "lnhrv_7d_pct", "lag": 7})["status"] == "pass"
    assert rc.window_days("e1rm_pct14:chest") == 28


def test_one_month_outlier_is_fragile(conn, patch) -> None:
    patch(_series(effect=0.0, outlier_month=10))
    hid = _hyp(conn, SPEC)
    _result(conn, hid)
    rep = rc.build(conn, "q", TODAY)
    c = _check(rep, "leave_month_out")
    assert c["status"] == "fragile" and "without 2026-10" in c["reason"]
    assert rep["data"]["label"] == "fragile"


def test_steady_effect_awaits_replication_and_a_look_replicates(conn, patch) -> None:
    patch(_series())
    hid = _hyp(conn, SPEC)
    _result(conn, hid, look=False)
    rep = rc.build(conn, "q", TODAY)
    assert rep["data"]["label"] == "awaiting_replication"
    assert rep["data"]["multiplicity"]["status"] == "exploratory"
    _result(conn, hid, look=True, effect=3.1)
    assert rc.build(conn, "q", TODAY)["data"]["label"] == "replicated"


def test_two_reruns_of_one_result_count_once(conn, patch) -> None:
    patch(_series())
    hid = _hyp(conn, SPEC)
    _result(conn, hid)
    _result(conn, hid)
    rep = rc.build(conn, "q", TODAY)
    assert rep["counts"]["independent_units"] == 1
    first, second = rc.record(conn, "q", TODAY), rc.record(conn, "q", TODAY)
    assert first["written"] == len(rep["data"]["checks"]) and second["written"] == 0
    n = conn.execute("SELECT count(*) FROM research_challenges").fetchone()[0]
    assert n == first["written"]


def test_underpowered_subgroup_is_skipped_with_a_reason(conn, patch) -> None:
    patch(_series(lift_days=4))  # lifting happened on only 4 days
    hid = _hyp(conn, SPEC)
    _result(conn, hid)
    c = _check(rc.build(conn, "q", TODAY), "prior_day_lifting")
    assert c["status"] == "skipped" and "underpowered subgroup" in c["reason"]
    assert "need 10" in c["reason"]


def test_fewer_than_three_months_skips_leave_month_out(conn, patch) -> None:
    patch(_series())
    hid = _hyp(conn, SPEC | {"start_date": "2026-11-01"})
    _result(conn, hid)
    c = _check(rc.build(conn, "q", TODAY), "leave_month_out")
    assert c["status"] == "skipped" and "need 3" in c["reason"]


def test_moved_flags_sign_reversal_and_threshold_cross() -> None:
    assert rc.moved(2.0, -0.1, SPEC) == "the effect reverses sign"
    assert "crosses" in (rc.moved(2.0, 0.2, SPEC) or "")
    assert rc.moved(2.0, 1.5, SPEC) is None
    assert rc.moved(-2.0, -0.2, SPEC | {"expected_sign": "-"}) is not None


def test_retired_study_never_reopens(conn, patch) -> None:
    patch(_series(effect=0.0, outlier_month=10))
    hid = _hyp(conn, SPEC, status="retired")
    _result(conn, hid)
    conn.execute(
        "INSERT INTO research_notebook (id, author, kind, ref, title, body) "
        "VALUES ('n1', 'lead', 'retirement', ?, 'Retired: q?', 'Quiet. Replacement: next-q')",
        [hid],
    )
    before = conn.execute("SELECT count(*) FROM research_notebook").fetchone()[0]
    rep = rc.build(conn, "q", TODAY)
    assert rep["data"]["retirement"]["replacement"] == "next-q"
    assert rep["data"]["simulation_input"] is True
    out = rc.record(conn, "q", TODAY)
    assert out["written"] == 0 and "frozen" in out["reason"]
    assert (
        conn.execute("SELECT status FROM research_hypotheses WHERE slug='q'").fetchone()[0]
        == "retired"
    )
    assert conn.execute("SELECT count(*) FROM research_results").fetchone()[0] == 1
    assert conn.execute("SELECT count(*) FROM research_notebook").fetchone()[0] == before


def test_unreviewed_findings_are_not_simulation_inputs(conn, patch) -> None:
    patch(_series())
    hid = _hyp(conn, SPEC, status="proposed")
    _result(conn, hid)
    assert rc.build(conn, "q", TODAY)["data"]["simulation_input"] is False


def test_objections_are_linked_notebook_entries_once(conn, patch) -> None:
    patch(_series(effect=0.0, outlier_month=10))
    hid = _hyp(conn, SPEC)
    _result(conn, hid)
    rc.record(conn, "q", TODAY)
    rc.record(conn, "q", TODAY)
    rows = conn.execute(
        "SELECT ref, title FROM research_notebook WHERE kind = 'objection'"
    ).fetchall()
    assert len(rows) == 1 and rows[0][0] == hid and "leave_month_out" in rows[0][1]


def test_no_eligible_result_and_unknown_slug(conn, patch) -> None:
    patch(_series())
    _hyp(conn, SPEC)
    rep = rc.build(conn, "q", TODAY)
    assert rep["status"] == "insufficient" and rep["data"]["label"] == "insufficient"
    assert rep["data"]["checks"] == []
    with pytest.raises(research.SpecError):
        rc.build(conn, "nope", TODAY)


def test_migration_creates_an_append_only_keyed_table(conn) -> None:
    sql = "INSERT INTO research_challenges (id, hypothesis_id, spec_hash, cutoff, check_id, version, status) VALUES (?, 'h', 's', '2026-12-13', 'c', 1, 'pass')"
    conn.execute(sql, ["a"])
    with pytest.raises(duckdb.ConstraintException):
        conn.execute(sql, ["b"])
    conn.execute(sql.replace("'c', 1", "'c', 2"), ["c"])  # a new check version is a new key


def test_block_experiment_still_withholds_its_verdict_before_the_look(conn, patch) -> None:
    patch(_series())
    before = block_experiment.score(conn, TODAY)
    hid = _hyp(conn, SPEC)
    _result(conn, hid)
    rc.record(conn, "q", TODAY)
    after = block_experiment.score(conn, TODAY)
    assert before["verdict"] == after["verdict"] == "pending"
    assert before == after


def test_route_unknown_slug_is_404(conn, monkeypatch) -> None:
    import pytest
    from fastapi import HTTPException

    from shc.api.routers import research as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn)
    with pytest.raises(HTTPException) as exc:
        router.challenges("no-such-question")
    assert exc.value.status_code == 404
