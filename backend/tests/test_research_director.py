"""Research Director: screening, ordering, merging and the read-only guarantees."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from conftest import seed_outcome_history

from shc import lab_queue, research, research_team, selflab
from shc import research_director as rd

TODAY = date(2026, 12, 14)  # a Monday
SPEC = {
    "exposure": {"feature": "sleep_hours", "a": {"max": 6}, "b": {"min": 6}},
    "outcome": "lnhrv_dev_pct",
    "min_effect": 1.0,
    "expected_sign": "+",
}
SCORE = {"value": 1.5, "uncertainty": 3.0, "decision": 1.0, "feasibility": 1.0, "novelty": 1.0}


def _hyp(conn, slug: str, spec: dict | str, status: str = "proposed", question: str = "q?") -> str:
    hid = f"h-{slug}"
    conn.execute(
        "INSERT INTO research_hypotheses (id, slug, question, spec, spec_hash, author, status) "
        "VALUES (?, ?, ?, ?, 'x', 'analyst', ?)",
        [hid, slug, question, spec if isinstance(spec, str) else json.dumps(spec), status],
    )
    return hid


@pytest.fixture
def owners(monkeypatch: pytest.MonkeyPatch):
    """Pin the existing owners so the tests exercise only the director's logic."""
    values = {TODAY - timedelta(days=k): 7.5 for k in range(1, 91)}  # never below 6 h
    monkeypatch.setattr(research, "validate_spec", lambda c, s: None)
    monkeypatch.setattr(
        research, "estimate", lambda c, s, registered: {"power": {"needed_per_arm": 10}}
    )
    monkeypatch.setattr(research, "value_score", lambda c, s, b, power=None: dict(SCORE))
    monkeypatch.setattr(research, "detectable_in_120d", lambda c, t=None: {})
    monkeypatch.setattr(research, "series", lambda c, n: values)
    return values


def test_ten_controls_with_no_control_opportunities_is_parked(conn, owners) -> None:
    _hyp(conn, "no-controls", SPEC)
    rep = rd.build(conn, TODAY)
    [c] = rep["data"]["parked"]
    assert c["screen"]["gate"] == "blocked" and c["opportunities"] == {
        "a": 0,
        "b": 90,
        "window_days": 90,
    }
    assert "control" in c["blocker"] and c["draft_request"].startswith("Draft measurement request")
    assert rep["data"]["top"] == [] and rep["status"] == "descriptive"


def test_screen_both_sides_of_every_limit() -> None:
    assert rd.screen(10, 0, 50)["gate"] == "blocked"
    assert rd.screen(None, 5, 5)["gate"] == "parked"
    ok = rd.screen(10, 9, 9)  # pace 0.1/day -> 100 days
    assert ok["gate"] == "ok" and ok["days"] == 100 and "optimistic" in ok["bound"]
    assert rd.screen(10, 7.5, 7.5)["days"] == 120 and rd.screen(10, 7.5, 7.5)["gate"] == "ok"
    assert rd.screen(10, 7, 7)["gate"] == "parked"  # 129 days > 120
    known = rd.screen(10, 9, 9, adherence=0.5)  # same opportunities, known adherence
    assert known["gate"] == "parked" and known["days"] == 200 and known["adherence_known"]


def test_eligible_ranked_by_score_then_effort_then_slug(conn, owners, monkeypatch) -> None:
    owners.update({TODAY - timedelta(days=k): 5.0 for k in range(1, 46)})  # control days exist
    scores = {"s-b": 2.0, "s-a": 1.0, "s-c": 1.0, "s-d": 1.0}
    specs = {
        "s-a": SPEC
        | {"outcome": "recovery_score", "seconds_per_response": 600, "expected_responses": 10},
        "s-b": SPEC | {"outcome": "sleep_hours"},
        "s-c": SPEC | {"outcome": "hrv_ms", "seconds_per_response": 60, "expected_responses": 10},
        "s-d": SPEC | {"outcome": "rhr_bpm"},
    }
    for slug, sp in specs.items():
        _hyp(conn, slug, sp)
    monkeypatch.setattr(
        research,
        "value_score",
        lambda c, s, b, power=None: (
            SCORE | {"value": scores[next(k for k, v in specs.items() if v == s)]}
        ),
    )
    rep = rd.build(conn, TODAY)
    assert [c["slug"] for c in rep["data"]["eligible"]] == ["s-b", "s-c", "s-a", "s-d"]
    assert [t["slug"] for t in rep["data"]["top"]] == ["s-b", "s-c", "s-a"]
    assert rep["data"]["top"][0]["score"] == SCORE | {
        "value": 2.0
    }  # passed through, not re-multiplied
    assert rep["status"] == "ready"


def test_invalid_spec_needs_design_with_no_score(conn, monkeypatch) -> None:
    monkeypatch.setattr(research, "detectable_in_120d", lambda c, t=None: {})
    _hyp(conn, "bad", "{}")
    rep = rd.build(conn, TODAY)
    [c] = rep["data"]["needs_design"]
    assert c["score"] is None and "no valid spec" in c["blocker"]


def test_duplicate_leads_merge_and_a_closed_repeat_cannot_return(conn, owners, monkeypatch) -> None:
    team = [
        {
            "researcher": "a",
            "agenda": {
                "open_leads": [
                    {"lead": "Does late caffeine cut HRV?", "priority": 3, "status": "open"},
                    {"lead": "Old idea", "priority": 1, "status": "closed"},
                    {"lead": "Court load and sleep", "priority": 2, "status": "chasing"},
                ]
            },
        },
        {
            "researcher": "b",
            "agenda": {
                "open_leads": [
                    {"lead": "does LATE caffeine cut hrv", "priority": 1, "status": "open"}
                ]
            },
        },
    ]
    monkeypatch.setattr(research_team, "team", lambda c: team)
    _hyp(conn, "court-sleep", SPEC, status="rejected", question="court load and sleep")
    rep = rd.build(conn, TODAY)
    [lead] = rep["data"]["needs_design"]
    assert len(lead["lifecycle_ids"]) == 2 and lead["priority"] == 1 and lead["score"] is None
    [rep_lead] = rep["data"]["repeats"]
    assert rep_lead["repeats"] == "court-sleep"
    assert all(not c["is_active_trial"] for c in rep["data"]["needs_design"])


def test_same_factor_and_outcome_merge_keeping_both_ids(conn, owners) -> None:
    owners.update({TODAY - timedelta(days=k): 5.0 for k in range(1, 46)})
    h1 = _hyp(conn, "one", SPEC)
    h2 = _hyp(conn, "two", SPEC | {"min_effect": 2.0})
    [c] = rd.build(conn, TODAY)["data"]["eligible"]
    assert sorted(c["lifecycle_ids"]) == sorted([h1, h2]) and c["merged_slugs"]


def test_proposal_matching_a_closed_design_is_parked(conn, owners) -> None:
    owners.update({TODAY - timedelta(days=k): 5.0 for k in range(1, 46)})
    _hyp(conn, "old", SPEC, status="rejected")
    _hyp(conn, "again", SPEC | {"min_effect": 3.0})
    rep = rd.build(conn, TODAY)
    assert [c["slug"] for c in rep["data"]["parked"]] == ["again"]
    assert rep["data"]["history"][0]["slug"] == "old" and rep["counts"]["eligible"] == 0


def test_full_lane_blocks_promotion_and_the_queue_is_untouched(conn) -> None:
    for slug, queued in (("running", False), ("waiting", True)):
        seed_outcome_history(conn, "hrv_next_morning")
        selflab.preregister(
            conn,
            slug=slug,
            hypothesis="h",
            manipulated="bed",
            condition_a="usual",
            condition_b="earlier",
            outcome_metric="hrv_next_morning",
            min_effect=2.0,
            started_on=date.today(),
            queued=queued,
        )
    before = conn.execute(
        "SELECT slug, status, started_on FROM experiments ORDER BY slug"
    ).fetchall()
    rep = rd.build(conn, date.today())
    [w] = rep["data"]["waiting_studies"]
    assert w["lane"]["promotable_now"] is False and "lane full" in w["lane"]["why"]
    assert w["is_active_trial"] is False and w["queue_position"] == 1
    assert [r["slug"] for r in rep["data"]["running"]] == ["running"]
    assert (
        conn.execute("SELECT slug, status, started_on FROM experiments ORDER BY slug").fetchall()
        == before
    )
    assert lab_queue.promote_queue(conn, date.today()) == []


def test_running_block_and_tables_unchanged_by_build(conn, owners) -> None:
    _hyp(conn, "p", SPEC)
    snap = [
        conn.execute(f"SELECT count(*) FROM {t}").fetchone()
        for t in ("research_hypotheses", "experiments", "research_notebook")
    ]
    rep = rd.build(conn, TODAY)
    again = [
        conn.execute(f"SELECT count(*) FROM {t}").fetchone()
        for t in ("research_hypotheses", "experiments", "research_notebook")
    ]
    assert snap == again
    assert (
        rep["data"]["monthly_block"]["state"]
        == lab_queue.lanes(conn, TODAY)["lanes"][2]["block"]["state"]
    )


def test_empty_queue_is_an_honest_answer(conn, monkeypatch) -> None:
    monkeypatch.setattr(research, "detectable_in_120d", lambda c, t=None: {})
    rep = rd.build(conn, TODAY)
    assert rep["status"] == "descriptive" and rep["data"]["top"] == [] and rep["reasons"]
    assert set(rep) == {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"}


def test_meta_validation_and_applicable_days_from_the_log(conn, monkeypatch) -> None:
    meta, bad = rd.parse_meta(
        {
            "decision_key": "lift_session",
            "seconds_per_response": 0,
            "expected_responses": 20,
            "applicable_days_90": 500,
        }
    )
    assert meta["decision_key"] == "lift_session" and meta["seconds_per_response"] is None
    assert len(bad) == 2
    days = {TODAY - timedelta(days=k): (3.0 if k % 2 else 0.0) for k in range(1, 91)}
    monkeypatch.setattr(research, "series", lambda c, n: days)
    got = rd.applicable_days(conn, {"decision_key": "lift_session", "applicable_days_90": 5}, TODAY)
    assert got == {"days": 45, "basis": "counted from logged working_sets"}
    assert rd.applicable_days(conn, {}, TODAY)["days"] is None
    eff = rd.effort({"seconds_per_response": 30, "expected_responses": 40}, got)
    assert eff["projected_minutes"] == 20.0 and eff["frequency_per_week"] == 3.5


def test_weekly_record_is_idempotent_per_week(conn, owners) -> None:
    first = rd.record_weekly(conn, TODAY)
    second = rd.record_weekly(conn, TODAY + timedelta(days=3))
    assert first["written"] and not second["written"] and first["id"] == second["id"]
    assert rd.week_key(TODAY) == "2026-W51"
    assert (
        conn.execute(
            "SELECT count(*) FROM research_notebook WHERE title LIKE 'Research Director%'"
        ).fetchone()[0]
        == 1
    )


def test_weekly_route_writes_one_note_per_week(conn, monkeypatch) -> None:
    import asyncio
    from contextlib import asynccontextmanager

    from shc.api.routers import research as router

    @asynccontextmanager
    async def _ctx():
        yield conn

    monkeypatch.setattr(router, "write_ctx", _ctx)
    first = asyncio.run(router.director_weekly())
    again = asyncio.run(router.director_weekly())
    assert first["written"] is True and again["written"] is False
    assert again["week"] == first["week"] and again["id"] == first["id"]


def test_get_route_returns_the_envelope_on_an_empty_database(conn, monkeypatch) -> None:
    from shc.api.routers import research as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn)
    out = router.director()
    assert out["status"] in {"descriptive", "insufficient", "ready"}
    assert {"as_of", "generated_at", "reasons", "counts", "data"} <= set(out)
