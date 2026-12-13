"""Where the plan changes: execution counts by plan position (synthetic data)."""

from __future__ import annotations

from datetime import timedelta

from test_execution_learning import A, B, C, D, _plan, _revision, _session

from shc import coach_questions as cq
from shc.training import execution_features as ef
from shc.training import execution_history as eh


def _week(conn, performed: list[list[str]], *, delivered: bool = True, no_session: bool = False):
    """One plan per week of A, B, C; ``performed[i]`` is what was logged that week."""
    for i, did in enumerate(performed):
        d = D - timedelta(days=7 * (len(performed) - 1 - i))
        _revision(conn, d, _plan((A, 3), (B, 3), (C, 3)), delivered=delivered)
        if not no_session:
            _session(conn, d, [(n, 3) for n in did])
    ef.process(conn, D - timedelta(days=60), D + timedelta(days=1))


def _pos(out, n):
    return next(p for p in out["data"]["positions"] if p["position"] == n)


def test_counts_denominators_dates_and_a_flag_with_enough_observations(conn) -> None:
    _week(conn, [[A, B, C], [A, C], [A, C]])
    out = eh.build(conn, 8, D)
    p1, p2 = _pos(out, 1), _pos(out, 2)
    assert (p1["eligible"], p1["performed"], p1["flag"]) == (3, 3, None)
    assert (p2["eligible"], p2["performed"], p2["omitted"]) == (3, 1, 2)
    assert p2["flag"] == {
        "kind": "repeated_change",
        "movement": ef.movement_key(B),
        "changed": 2,
        "of": 3,
    }
    assert [x["date"] for x in p2["dates"]] == sorted(
        (x["date"] for x in p2["dates"]), reverse=True
    )
    assert len(p2["dates"]) == 3 and not p2["descriptive_only"]
    assert out["counts"]["eligible"] == 9 and out["status"] == "descriptive"


def test_few_observations_are_descriptive_and_never_flagged(conn) -> None:
    _week(conn, [[A, C], [A, C]])
    p2 = _pos(eh.build(conn, 8, D), 2)
    assert p2["omitted"] == 2 and p2["eligible"] == 2
    assert p2["descriptive_only"] is True and p2["flag"] is None


def test_undelivered_and_no_session_are_not_skips(conn) -> None:
    _week(conn, [[A, B, C]] * 2 + [[A, B, C]])
    d = D + timedelta(days=-30)
    _revision(conn, d, _plan((A, 3), (B, 3)), delivered=False)
    ef.process(conn, d, d + timedelta(days=1))
    out = eh.build(conn, 8, D)
    assert out["counts"]["excluded_by_reason"]["not_delivered"] == 1
    assert _pos(out, 2)["eligible"] == 3
    other = D - timedelta(days=3)
    _revision(conn, other, _plan((A, 3), (B, 3)))
    ef.process(conn, other, other + timedelta(days=1))
    q = _pos(eh.build(conn, 8, D), 2)
    assert q["unknown"] == 1 and q["omitted"] == 0 and q["planned"] == q["eligible"] + 1


def test_links_the_open_p4_question_and_the_route_is_read_only(conn, monkeypatch) -> None:
    _week(conn, [[A, B, C], [A, C], [A, C]])
    assert cq.queue_p4_questions(conn, D)["created"] == 1
    p2 = _pos(eh.build(conn, 8, D), 2)
    assert p2["question_id"]
    from shc.api.routers import execution_history as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    before = conn.execute("SELECT count(*) FROM execution_features").fetchone()
    out = router.execution_history_route(weeks=8)
    assert {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"} <= set(out)
    assert conn.execute("SELECT count(*) FROM execution_features").fetchone() == before


def test_empty_history_is_insufficient_not_an_error(conn) -> None:
    out = eh.build(conn, 8, D)
    assert out["status"] == "insufficient" and out["data"]["positions"] == []
