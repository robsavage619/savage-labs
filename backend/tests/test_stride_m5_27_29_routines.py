"""STRIDE milestone 5, acceptance 27-29: routines, identity selection, no-history."""

from __future__ import annotations

from pathlib import Path

import pytest

from shc.stride.fixture import demo_local, demo_now, demo_records
from shc.stride.routines import ROUTINES, run_routine

FRONT = Path(__file__).parents[2] / "frontend/app/stride/_components"


def _run(rid: str, **kw):
    return run_routine(rid, demo_records(), demo_local(), demo_now(), **kw)


def test_stride_27_nine_routines_are_deterministic_and_inert() -> None:
    assert set(ROUTINES) == {
        "morning", "catchup", "unblock", "promises", "standup", "prep", "shutdown", "weekly", "retro",
    }  # fmt: skip
    for rid in ROUTINES:
        a, b = _run(rid, query="jo"), _run(rid, query="jo")
        assert a == b and a.sample and "not live" in a.sample_label
        assert not a.sends and not a.changes_calendar and not a.acknowledges


def test_stride_27_morning_offers_plan_and_shows_hard_stop() -> None:
    p = _run("morning")
    assert "plan_my_day" in p.offers
    assert p.sections[0].items[0].text.startswith("18 min until")


def test_stride_27_palette_and_buttons_share_one_handler() -> None:
    api = (Path(__file__).parents[2] / "frontend/app/stride/_components").glob("routines-*.tsx")
    texts = {p.name: p.read_text() for p in api}
    if not texts:
        pytest.skip("frontend components not present")
    palette = next(t for n, t in texts.items() if "palette" in n)
    assert palette.count("openRoutine(") >= 2 and "runRoutine(" in palette
    assert "isEditable" in palette and "Escape" in palette


def test_stride_28_two_alexes_require_identity_selection_before_context() -> None:
    p = _run("prep", query="Alex")
    assert p.status == "needs_selection" and p.sections == []
    assert sorted(c.name for c in p.candidates) == ["Alex Kim", "Alex Rivera"]
    chosen = _run("prep", query="Alex", person_id="alex-kim")
    assert chosen.status == "ok" and chosen.sections
    assert "Alex Rivera" not in repr(chosen.sections)


def test_stride_28_single_match_resolves_without_selection() -> None:
    p = _run("prep", query="Jo")
    assert p.status == "ok"
    assert any("Friday coverage" in i.text for s in p.sections for i in s.items)


@pytest.mark.parametrize("rid", ["weekly", "retro"])
def test_stride_29_no_baseline_means_no_history_claims(rid: str) -> None:
    p = _run(rid)
    assert p.status == "no_history"
    assert any("No baseline" in g for g in p.gaps)
    assert [s for s in p.sections if s.title == "Current snapshot"]
    assert all(not s.items for s in p.sections if s.title == "Repeated delays")


def test_stride_29_unknown_routine_and_audience() -> None:
    with pytest.raises(ValueError):
        _run("nope")
    with pytest.raises(ValueError):
        _run("weekly", audience="everyone")
