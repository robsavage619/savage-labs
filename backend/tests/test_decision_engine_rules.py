"""Volume and menu rule codes reach the decision record, and change nothing the coach says."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from test_decision import _moves, _rec

from shc.training import decision as dc
from shc.training import decision_build as db
from shc.training import rules

VOL = [
    {"muscle": "chest", "rule": "volume_progressing_add", "modifiers": ["volume_add_shrunk"]},
    {"muscle": "lats", "rule": "volume_in_range_hold", "modifiers": []},
]
SEL = [
    {"exercise": "Incline Press", "rule": "select_kept_progressing"},
    {"exercise": "Lateral Raise", "rule": "select_swapped_in"},
]


def test_codes_land_in_facts_and_in_the_rules_that_fired() -> None:
    r = _rec(volume_rules=VOL, selection_rules=SEL)
    keys = [f["key"] for f in r["facts"]]
    assert keys.count("volume_rule") == 2 and keys.count("selection_rule") == 2
    fired = {x["code"] for x in r["rules"]}
    assert {"volume_progressing_add", "volume_add_shrunk", "volume_in_range_hold"} <= fired
    assert {"select_kept_progressing", "select_swapped_in"} <= fired
    assert fired <= (
        set(rules.RULES)
        | set(rules.CAP_RULES)
        | set(rules.VOLUME_RULES)
        | set(rules.SELECTION_RULES)
        | set(rules.LANDMARK_RULES)
        | set(rules.MESO_RULES)
        | set(rules.SESSION_RULES)
        | set(rules.LOAD_RULES)
        | set(rules.RANK_RULES)
    )


def test_the_coach_text_and_reasons_are_identical_with_and_without_them() -> None:
    plain, rich = _rec(), _rec(volume_rules=VOL, selection_rules=SEL)
    assert rich["reasons"] == plain["reasons"]
    assert dc.render(rich)["text"] == dc.render(plain)["text"]


def test_an_unregistered_code_is_dropped_not_cited() -> None:
    r = _rec(volume_rules=[{"muscle": "chest", "rule": "volume_made_up", "modifiers": []}])
    assert "volume_made_up" not in {x["code"] for x in r["rules"]}


def test_a_dropped_exercise_takes_its_selection_code_with_it() -> None:
    r = _rec(minutes=75, selection_rules=SEL)
    assert r["short_variant"]
    gone = set(r["short_variant"]["dropped"])
    new = dc.adopt_variant(r, of_revision=1)
    left = {f["value"] for f in new["facts"] if f["key"] == "selection_rule"}
    assert not left & gone
    fired = {x["code"] for x in new["rules"]}
    for s in SEL:
        assert (s["rule"] in fired) == (s["exercise"] not in gone)


def _rx() -> SimpleNamespace:
    muscles = [
        SimpleNamespace(
            muscle="chest",
            rule="volume_progressing_add",
            modifiers=["volume_rpe_damped"],
            landmark_source="personal",
            scored_weeks=8,
        ),
        SimpleNamespace(
            muscle="quads",
            rule="volume_in_range_hold",
            modifiers=[],
            landmark_source="population",
            scored_weeks=0,
        ),
    ]
    menu = {"chest": [{"exercise": "Incline Press", "rule": "select_kept_progressing"}]}
    return SimpleNamespace(muscles=muscles, exercise_science=menu)


def test_engine_rules_keeps_only_the_session_muscles_and_menu_lifts(conn, monkeypatch) -> None:
    import shc.api.routers.training as tr

    monkeypatch.setattr(tr, "shared_prescription", lambda conn, planning_date=None: _rx())
    vol, sel, missing = db.engine_rules(conn, date(2026, 12, 14), _moves())
    assert [v["muscle"] for v in vol] == ["chest"]
    assert vol[0]["modifiers"] == ["volume_rpe_damped"]
    assert vol[0]["landmarks"] == "personal"
    assert vol[0]["scored"] is True
    assert sel == [{"exercise": "Incline Press", "rule": "select_kept_progressing"}]
    assert missing == []


def test_a_failed_prescription_is_an_unknown_not_silence(conn, monkeypatch) -> None:
    import shc.api.routers.training as tr

    def boom(conn, planning_date=None):
        raise RuntimeError("no prescription")

    monkeypatch.setattr(tr, "shared_prescription", boom)
    vol, sel, missing = db.engine_rules(conn, date(2026, 12, 14), _moves())
    assert (vol, sel, missing) == ([], [], ["engine_rules"])


@pytest.mark.parametrize("fact_key", ["volume_rule", "selection_rule"])
def test_each_fact_names_its_source(fact_key: str) -> None:
    r = _rec(volume_rules=VOL, selection_rules=SEL)
    f = next(f for f in r["facts"] if f["key"] == fact_key)
    assert f["source"] in ("weekly_prescription", "exercise_menu") and f["rule"]


def test_each_landmark_source_cites_its_own_rule() -> None:
    vol = [
        {"muscle": m, "rule": "volume_in_range_hold", "modifiers": [], "landmarks": src}
        for m, src in (
            ("chest", "population"),
            ("lats", "personal"),
            ("biceps", "personal_floored"),
        )
    ]
    fired = {x["code"] for x in _rec(volume_rules=vol)["rules"]}
    assert {"landmarks_population", "landmarks_personal", "landmarks_personal_floored"} <= fired
    assert all(
        f.get("landmarks") for f in _rec(volume_rules=vol)["facts"] if f["key"] == "volume_rule"
    )
    assert not any(
        c.startswith("landmarks_") for c in {x["code"] for x in _rec(volume_rules=VOL)["rules"]}
    )


def test_scoring_rules_cite_only_a_scored_muscle_and_block_rules_only_in_a_block() -> None:
    scored = [{"muscle": "chest", "rule": "volume_in_range_hold", "modifiers": [], "scored": True}]
    unscored = [{"muscle": "chest", "rule": "volume_in_range_hold", "modifiers": []}]
    fired = {x["code"] for x in _rec(volume_rules=scored)["rules"]}
    assert {"scoring_e1rm_estimate", "scoring_trend_bands"} <= fired
    assert not {"scoring_e1rm_estimate", "meso_block_length"} & {
        x["code"] for x in _rec(volume_rules=unscored)["rules"]
    }
    block = _rec(meso={"planned_weeks": 7, "week": 3, "deload": False})
    assert {"meso_block_length", "meso_rpe_ramp"} <= {x["code"] for x in block["rules"]}
    fact = next(f for f in block["facts"] if f["key"] == "mesocycle_plan")
    assert (fact["value"], fact["week"], fact["deload"]) == (7, 3, False)


def test_session_rules_follow_the_day_the_window_and_the_trim() -> None:
    full = {x["code"] for x in _rec()["rules"]}
    assert "session_rotation" in full and "session_window" not in full
    assert "session_trim_order" in full, "the default record offers a shorter variant"
    assert "session_window" in {x["code"] for x in _rec(minutes=45)["rules"]}
    adopted = {x["code"] for x in dc.adopt_variant(_rec(), 1)["rules"]}
    assert {"session_window", "session_trim_order", "session_rotation"} <= adopted
    assert "session_rotation" not in {x["code"] for x in _rec(session_day=None)["rules"]}


def test_load_rules_cite_only_the_lifts_that_carry_them() -> None:
    def codes(*names: str) -> set[str]:
        mv = [dc.Movement(n, "chest", "compound", 3, frozenset({"chest"})) for n in names]
        return {x["code"] for x in _rec(movements=mv)["rules"]}

    assert not codes("Bench Press (Barbell)") & set(rules.LOAD_RULES)
    assert "load_per_hand" in codes("Incline Press (Dumbbell)")
    assert "load_unilateral_half_set" in codes("Preacher Curl (Left)")
    assert "load_unilateral_half_set" not in codes("Incline Press (Dumbbell)")


def test_rank_rules_follow_the_scheduled_session_the_court_and_the_trial() -> None:
    def codes(**kw: object) -> set[str]:
        return {x["code"] for x in _rec(**kw)["rules"]} & set(rules.RANK_RULES)

    assert not codes()
    base = {"key": "Lower-A", "region": "lower", "court_adjacent": False}
    got = codes(scheduled=base, trials=[])
    assert got == {"schedule_rank_owed_volume", "schedule_rank_stability"}
    assert "schedule_rank_court_adjacency" in codes(
        scheduled={**base, "court_adjacent": True}, trials=[]
    )
    assert "schedule_rank_trial_coverage" in codes(scheduled=base, trials=["pre_lift_caffeine"])
    assert "schedule_rank_trial_coverage" not in codes(trials=["pre_lift_caffeine"])
