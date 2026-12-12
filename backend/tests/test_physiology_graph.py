from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from shc import block_experiment
from shc import physiology_graph as pg

TODAY = date(2026, 12, 14)
SPEC = {
    "exposure": {"feature": "sleep_hours", "a": {"max": 6}, "b": {"min": 7}},
    "outcome": "hrv_ms",
    "expected_sign": "+",
    "min_effect": 1,
    "adjust": ["steps"],
    "lag": 1,
}


def _hyp(conn, slug, status="active", spec=None, belief=None) -> str:
    hid = f"h-{slug}"
    conn.execute(
        "INSERT INTO research_hypotheses (id, slug, question, spec, spec_hash, belief_id, "
        "author, status) VALUES (?, ?, ?, ?, ?, ?, 'a', ?)",
        [hid, slug, f"Q {slug}", json.dumps(spec or SPEC), f"hash-{slug}", belief, status],
    )
    return hid


def _result(conn, rid, hid, effect, verdict="supported", run="2026-12-01 10:00:00", n=20) -> None:
    conn.execute(
        "INSERT INTO research_results (id, hypothesis_id, run_at, n_a, n_b, effect, ci_low, "
        "ci_high, verdict) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [rid, hid, datetime.fromisoformat(run), n, n, effect, effect - 1, effect + 1, verdict],
    )


def _belief(conn, bid, source) -> None:
    conn.execute(
        "INSERT INTO research_beliefs (id, claim, outcome, prior_mean, prior_sd, prior_source, "
        "post_mean, post_sd) VALUES (?, 'claim <b>x</b>', 'hrv_ms', 0, 1, ?, 0, 1)",
        [bid, source],
    )


def _edges(out):
    return {e["spec_version"]: e for e in out["data"]["edges"]}


def test_observational_never_labeled_randomized(conn) -> None:
    hid = _hyp(conn, "obs")
    _result(conn, "r1", hid, 2.0)
    conn.execute(
        "INSERT INTO experiments (id, slug, hypothesis, manipulated, condition_a, condition_b, "
        "outcome_metric, design) VALUES ('e1', 'obs-exp', 'h', 'x', 'a', 'b', 'hrv_ms', "
        "'observational'), ('e2', 'rnd-exp', 'h', 'y', 'a', 'b', 'hrv_ms', 'randomized_alternating')"
    )
    e = _edges(pg.build(conn, TODAY))
    assert e["hash-obs"]["evidence_type"] == "observational"
    assert e["obs-exp"]["evidence_type"] == "observational"
    assert e["rnd-exp"]["evidence_type"] == "randomized"
    assert e["rnd-exp"]["status"] == "pending"


def test_missing_prior_citation_stays_missing(conn) -> None:
    _belief(conn, "b1", "   ")
    _belief(conn, "b2", "Smith 2020")
    _result(conn, "r1", _hyp(conn, "nocite", belief="b1"), 1.0)
    _result(conn, "r2", _hyp(conn, "cited", belief="b2", spec={**SPEC, "lag": 2}), 1.0)
    _result(conn, "r3", _hyp(conn, "noprior", spec={**SPEC, "lag": 3}), 1.0)
    e = _edges(pg.build(conn, TODAY))
    assert e["hash-nocite"]["prior"]["citation"] is None
    assert "prior_citation" in e["hash-nocite"]["missing"]
    assert e["hash-cited"]["prior"]["citation"] == "Smith 2020"
    assert e["hash-noprior"]["prior"] is None


def test_opposed_results_stay_separate_and_flagged(conn) -> None:
    _result(conn, "r1", _hyp(conn, "pos"), 2.0)
    _result(conn, "r2", _hyp(conn, "neg", spec={**SPEC, "lag": 0}), -2.0, verdict="against")
    out = pg.build(conn, TODAY)
    e = _edges(out)
    assert len(out["data"]["edges"]) == 2
    assert e["hash-pos"]["opposed_by"] == [e["hash-neg"]["key"]]
    assert e["hash-neg"]["status"] == "contradicted"


def test_withdrawn_hidden_by_default_and_keeps_reason(conn) -> None:
    hid = _hyp(conn, "old", status="retired")
    _result(conn, "r1", hid, 2.0)
    conn.execute(
        "INSERT INTO research_notebook (id, author, kind, ref, title, body) "
        "VALUES ('n1', 'a', 'retirement', ?, 'Retired', '<script>alert(1)</script> data drift')",
        [hid],
    )
    hidden = pg.build(conn, TODAY)
    assert hidden["data"]["edges"] == []
    assert hidden["counts"]["excluded_by_reason"]["withdrawn_hidden"] == 1
    shown = pg.build(conn, TODAY, include_withdrawn=True)["data"]["edges"][0]
    assert shown["status"] == "withdrawn"
    assert shown["last_status_before_withdrawal"] == "supported"
    assert "data drift" in shown["withdrawal"]["reason"]
    assert shown["history"]


def test_unreviewed_excluded_and_prose_unlinked(conn) -> None:
    _hyp(conn, "prop", status="proposed")
    _hyp(conn, "bad", spec={"note": "prose only"})
    _belief(conn, "b9", "none")
    out = pg.build(conn, TODAY)
    assert out["data"]["edges"] == [] and out["status"] == "insufficient"
    assert out["counts"]["excluded_by_reason"]["unreviewed_proposed"] == 1
    kinds = {u["type"]: u["reason"] for u in out["data"]["unlinked"]}
    assert set(kinds) == {"hypothesis", "belief"}


def test_reruns_dedupe_latest_with_history(conn) -> None:
    hid = _hyp(conn, "rerun")
    _result(conn, "r1", hid, 2.0, run="2026-11-01 10:00:00")
    _result(conn, "r2", hid, 2.0, run="2026-11-02 10:00:00")
    _result(conn, "r3", hid, 3.0, verdict="direction", run="2026-12-01 10:00:00")
    e = pg.build(conn, TODAY)["data"]["edges"][0]
    assert e["effect"] == 3.0 and e["status"] == "inconclusive"
    assert [(h["effect"], h["runs"]) for h in e["history"]] == [(3.0, 1), (2.0, 2)]


def test_pending_fixed_block_shows_protocol_and_review_date_only(conn) -> None:
    conn.execute(
        "INSERT INTO experiments (id, slug, hypothesis, manipulated, condition_a, condition_b, "
        "outcome_metric, design) VALUES ('eb', ?, 'h', 'biceps_split', 'a', 'b', 'hrv_ms', "
        "'randomized_alternating')",
        [block_experiment.SLUG],
    )
    e = pg.build(conn, TODAY)["data"]["edges"][0]
    assert e["evidence_type"] == "fixed_block" and e["status"] == "pending"
    assert e["effect"] is None and e["interval"] is None and e["independent_n"] is None
    assert e["protocol"]["slug"] == block_experiment.SLUG and e["review_on"]


def test_outcome_filter_domain_validation_and_text_only(conn) -> None:
    _result(conn, "r1", _hyp(conn, "a"), 1.0)
    _result(conn, "r2", _hyp(conn, "b", spec={**SPEC, "outcome": "rhr_bpm"}), 1.0)
    out = pg.build(conn, TODAY, outcome="rhr_bpm")
    assert [e["outcome"] for e in out["data"]["edges"]] == ["rhr_bpm"]
    assert len(out["data"]["outcomes"]) == 2
    with pytest.raises(ValueError):
        pg.build(conn, TODAY, domain="nope")
    src = Path(__file__).parents[2] / "frontend/components/lab-graph.tsx"
    if src.exists():
        assert "dangerouslySetInnerHTML" not in src.read_text()


def test_no_database_writes(conn) -> None:
    _result(conn, "r1", _hyp(conn, "w"), 1.0)
    tables = [r[0] for r in conn.execute("SHOW TABLES").fetchall()]
    before = {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone() for t in tables}
    pg.build(conn, TODAY)
    after = {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone() for t in tables}
    assert before == after


def test_route_returns_envelope_and_422_on_bad_domain(conn, monkeypatch) -> None:
    import pytest
    from fastapi import HTTPException

    from shc.api.routers import research as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    out = router.evidence_graph(domain="all", outcome=None, include_withdrawn=False)
    assert {"as_of", "status", "data"} <= set(out)
    with pytest.raises(HTTPException) as exc:
        router.evidence_graph(domain="not-a-domain", outcome=None, include_withdrawn=False)
    assert exc.value.status_code == 422
