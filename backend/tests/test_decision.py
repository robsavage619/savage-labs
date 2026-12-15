"""P3: decision record, coach contract, trial blocking in the schedule, endpoints."""

from __future__ import annotations

import json
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from test_training_schedule import MON, _inputs

from shc.api.routers import decisions as router
from shc.training import decision as dc
from shc.training.session_order import Movement
from shc.training_schedule import decide

D = date(2026, 12, 14)


class _Keep:
    """Wraps the shared test connection so the endpoint's close() leaves it open."""

    def __init__(self, conn) -> None:
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    def close(self) -> None:
        return None


@pytest.fixture
def client(conn, monkeypatch) -> TestClient:
    monkeypatch.setattr(router, "get_read_conn", lambda: _Keep(conn))
    app = FastAPI()
    app.include_router(router.router, prefix="/api")
    return TestClient(app)


CHEST = frozenset({"chest", "triceps"})


def _moves() -> list[Movement]:
    return [
        Movement("Incline Press", "chest", "benchmark", 4, CHEST, protected=True),
        Movement("Row", "lats", "compound", 4, frozenset({"lats", "biceps"})),
        Movement("Lateral Raise", "side_delts", "isolation", 3, frozenset({"side_delts"})),
        Movement("Plank", "abs", "core", 2, frozenset({"abs"})),
    ]


def _rec(**kw) -> dict:
    base: dict[str, Any] = dict(
        plan_date=D,
        phase="cut",
        session_day="Upper-A",
        minutes=75,
        minutes_source="confirmed_availability",
        gates={"max_intensity": "moderate"},
        as_of=str(D),
        next_day={"court_minutes": 120, "court_priority": "fixed"},
        movements=_moves(),
        benchmark="Incline Press",
    )
    return dc.build_record(**(base | kw))


def test_record_facts_have_ids_sources_and_every_reason_cites_real_facts() -> None:
    r = _rec()
    ids = {f["id"] for f in r["facts"]}
    assert all({"id", "kind", "key", "value", "source", "as_of"} <= f.keys() for f in r["facts"])
    assert r["reasons"] and all(set(x["fact_ids"]) <= ids for x in r["reasons"])
    codes = {x["code"] for x in r["reasons"]}
    assert {"protect_court_slot", "hold_benchmark", "gate_limit", "cut_priority_retention"} <= codes
    assert r["protected"][0] == "Incline Press" and "Plank" in r["optional"]


def test_short_variant_is_validated_and_never_just_the_tail() -> None:
    sv = _rec()["short_variant"]
    assert sv and sv["keeps"][0] == "Incline Press" and "Plank" in sv["dropped"]


def test_first_screen_is_at_most_ninety_words_and_rendered_from_the_record() -> None:
    out = dc.render(_rec())
    assert out["source"] == "template" and len(out["text"].split()) <= dc.FIRST_SCREEN_MAX_WORDS
    assert "Upper-A" in out["text"] and "75" in out["text"]


def test_a_valid_draft_adds_connective_copy_and_the_record_is_unchanged() -> None:
    r = _rec()
    before = json.dumps(r, sort_keys=True)
    out = dc.render(
        r, {"reason_ids": ["hold_benchmark"], "connective": "Keep the first lift crisp."}
    )
    assert out["source"] == "model" and out["text"].endswith("Keep the first lift crisp.")
    assert json.dumps(r, sort_keys=True) == before


def test_hallucinated_reason_and_nonexistent_fact_fall_back_to_the_template() -> None:
    r = _rec()
    for draft in (
        {"reason_ids": ["made_up_reason"], "connective": "ok"},
        {"fact_ids": ["f99"], "connective": "ok"},
    ):
        out = dc.render(r, draft)
        assert out["source"] == "template" and out["rejected"]


def test_invented_numbers_certainty_and_future_dates_are_rejected() -> None:
    r = _rec()
    for text in (
        "Add 7 sets of curls.",
        "This is guaranteed to work.",
        "Revisit on 2027-01-01.",
    ):
        assert dc.validate_draft({"connective": text}, r), text
    assert dc.validate_draft({"connective": "Keep it smooth."}, r) == []


def test_stale_evidence_and_partial_output_are_rejected() -> None:
    r = _rec()
    r["facts"][0]["as_of"] = str(D - timedelta(days=60))
    assert any(
        "stale" in e for e in dc.validate_draft({"reason_ids": ["cut_priority_retention"]}, r)
    )
    assert dc.validate_draft(None, r) == ["no draft"]
    assert dc.render(r, {})["source"] == "template"


def test_rest_and_unavailable_days_never_invent_a_workout() -> None:
    for status, word in (("rest", "Rest"), ("unavailable", "No valid session")):
        r = _rec(plan_status=status, session_day=None, movements=None, next_day=None)
        text = dc.render(r)["text"]
        assert text.startswith(word) and "Upper" not in text


def test_unknown_preference_is_listed_and_fingerprints_are_stable() -> None:
    r = _rec(unknowns=["gym_time"])
    assert r["unknowns"][0] == "gym_time" and "unknown: gym_time" in "\n".join(dc.summary_lines(r))
    assert dc.fingerprint({"a": 1, "b": 2}) == dc.fingerprint({"b": 2, "a": 1})
    assert dc.summary_lines(None) == []


def test_a_trial_that_the_schedule_cannot_serve_raises_a_protocol_alert_not_a_change() -> None:
    inp = _inputs(MON, {1: {"gym": 60}}, trial_holds=(("bench-study", "Bench Press", "upper"),))
    out = decide(inp)
    alerts = out["protocol_alerts"]
    assert (
        alerts and alerts[0]["slug"] == "bench-study" and "Protocol alert" in alerts[0]["message"]
    )
    assert alerts[0]["needed"] == 2 and alerts[0]["scheduled"] < 2


def test_a_trial_the_schedule_can_serve_is_not_flagged() -> None:
    spec = {i: {"gym": 60} for i in range(7)}
    inp = _inputs(MON, spec, trial_holds=(("bench-study", "Bench Press", "upper"),))
    assert decide(inp)["protocol_alerts"] == []


def test_decision_endpoints_are_read_only_and_404_without_a_record(client) -> None:
    assert client.get("/api/training/decisions/2026-12-14").status_code == 404
    pre = client.get("/api/training/preview")
    assert pre.status_code == 200
    body = pre.json()
    assert body["proposal"] is True and body["read_only"] is True and body["shadow"] is True


def test_every_reason_code_has_a_registry_entry_and_back():
    from shc.training import rules

    assert set(rules.RULES) == set(dc.REASON_TEXT)


def test_record_stores_the_rules_that_fired_and_their_sources():
    from shc.training import rules

    rec = _rec(
        minutes=40,
        benchmark="Incline Press",
        movements=_moves(),
        gates={"max_intensity": "moderate"},
        trials=["pre_lift_caffeine"],
        owed_regions=["chest"],
    )
    fired = {r["code"] for r in rec["reasons"]}
    assert {r["code"] for r in rec["rules"]} - set(rules.SESSION_RULES) - set(
        rules.LOAD_RULES
    ) == fired
    for r in (r for r in rec["rules"] if r["code"] in rules.RULES):
        rule = rules.RULES[r["code"]]
        assert r["version"] == rule.version
        assert r["content_hash"] == rules.content_hash(rule)
    assert "nunes-2021" in rec["lab_refs"] and "murphy-koehler-2022" in rec["lab_refs"]
    assert rec["lab_refs"] == sorted(set(rec["lab_refs"]))


def test_editing_a_rule_changes_its_hash_but_not_a_stored_record():
    from dataclasses import replace

    from shc.training import rules

    rec = _rec(benchmark="Incline Press", movements=_moves())
    stored = next(r for r in rec["rules"] if r["code"] == "hold_benchmark")
    current = rules.RULES["hold_benchmark"]
    edited = replace(current, version=current.version + 1, claim="changed")
    assert rules.content_hash(edited) != stored["content_hash"]
    assert stored["version"] == current.version


def test_adopted_variant_regenerates_rules_with_its_reasons():
    rec = _rec(minutes=75, benchmark="Incline Press", movements=_moves())
    assert rec["short_variant"]
    from shc.training import rules

    new = dc.adopt_variant(rec, of_revision=1)
    assert {r["code"] for r in new["rules"]} - set(rules.SESSION_RULES) - set(
        rules.LOAD_RULES
    ) - set(rules.RANK_RULES) == {r["code"] for r in new["reasons"]}


def test_unverified_population_evidence_falls_back_and_is_listed_as_unknown():
    from shc.training import rules

    assert not rules.may_adjust("cut_priority_retention")
    assert rules.may_adjust("hold_benchmark") and rules.may_adjust("gate_limit")
    assert rules.may_adjust("protect_court_slot")
    rec = _rec(benchmark="Incline Press", movements=_moves())
    assert "evidence_unverified" in rec["unknowns"]
    status = {r["code"]: r["evidence"] for r in rec["rules"]}
    assert status["cut_priority_retention"] == "unverified"
    assert status["hold_benchmark"] == "verified"


def test_a_record_without_the_cut_phase_carries_no_evidence_gap():
    rec = _rec(benchmark="Incline Press", movements=_moves(), phase="build")
    assert not any(u.startswith("evidence_") for u in rec["unknowns"])


def test_a_verified_source_opens_the_gate_and_a_withdrawn_one_closes_it(monkeypatch):
    from dataclasses import replace

    from shc.training import rules

    base = rules.RULES["hold_benchmark"]
    src = base.sources[0]
    for status, may, unknown in (
        ("verified", True, None),
        ("withdrawn", False, "evidence_withdrawn"),
    ):
        entry = replace(base, sources=(replace(src, status=status),))
        monkeypatch.setitem(rules.RULES, "hold_benchmark", entry)
        assert rules.may_adjust("hold_benchmark") is may
        rec = _rec(benchmark="Incline Press", movements=_moves(), phase="build")
        assert ("evidence_unverified" in rec["unknowns"]) is False
        assert (unknown in rec["unknowns"]) is (unknown is not None)
        ids = next(r for r in rec["rules"] if r["code"] == "hold_benchmark")["source_ids"]
        assert (src.id in ids) is (status != "withdrawn")


def test_record_names_the_gate_caps_that_fired_and_ignores_unknown_ones() -> None:
    rec = _rec(gates={"max_intensity": "low", "caps": ["hrv_red_cap", "not_a_cap"]})
    caps = [f for f in rec["facts"] if f["key"] == "gate_cap"]
    assert [f["value"] for f in caps] == ["hrv_red_cap"]
    gate = next(r for r in rec["reasons"] if r["code"] == "gate_limit")
    assert set(f["id"] for f in caps) <= set(gate["fact_ids"])
    cited = {r["code"] for r in rec["rules"]}
    assert "hrv_red_cap" in cited and "gate_limit" in cited
    assert "not_a_cap" not in cited
    assert "gate_cap" not in {f["key"] for f in _rec()["facts"]}
