from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from shc import schedules
from shc.schedules import ScheduleInputError, build

MON = "2026-12-14"


def _req(avail=None, locked=None, slots=(), **kw):
    return {
        "week_start": MON,
        "available_minutes": avail or [60] * 7,
        "locked_minutes": locked or [0] * 7,
        "optional_slots": list(slots),
        **kw,
    }


def _slot(sid, day=0, kind="lift", minutes=45, **kw):
    return {"id": sid, "day": day, "kind": kind, "minutes": minutes, **kw}


def _ids(out):
    return [o["slot_ids"] for row in out["data"]["frontier"] for o in row["options"]]


def test_60_cannot_hold_two_45_but_90_can() -> None:
    slots = [_slot("a"), _slot("b")]
    tight = build(_req(avail=[60] + [0] * 6, slots=slots))
    assert ["a", "b"] not in _ids(tight)
    assert tight["counts"]["excluded_by_reason"]["exceeds_day_residual"] == 1
    roomy = build(_req(avail=[90] + [0] * 6, slots=slots, objectives=["lift_minutes"]))
    assert ["a", "b"] in _ids(roomy)


def test_dominated_subsets_vanish_and_ties_persist() -> None:
    slots = [_slot("a", day=0), _slot("b", day=1), _slot("c", day=1, kind="cardio")]
    out = build(_req(avail=[60, 60, 0, 0, 0, 0, 0], slots=slots, objectives=["lift_days"]))
    rows = out["data"]["frontier"]
    assert len(rows) == 1 and rows[0]["objectives"] == {"lift_days": 2}
    assert [o["slot_ids"] for o in rows[0]["options"]] == [["a", "b"]]
    assert out["data"]["subsets_dominated"] == out["data"]["subsets_feasible"] - 1
    tie = build(
        _req(avail=[60] + [0] * 6, slots=[_slot("x"), _slot("y")], objectives=["lift_days"])
    )
    assert [o["slot_ids"] for o in tie["data"]["frontier"][0]["options"]] == [["x"], ["y"]]


def test_locked_minutes_reduce_residual_and_persist() -> None:
    out = build(_req(avail=[90] + [0] * 6, locked=[60] + [0] * 6, slots=[_slot("a")]))
    assert out["data"]["days"][0] == {"day": 0, "available": 90, "locked": 60, "residual": 30}
    assert out["status"] == "insufficient"


def test_empty_feasible_set_shows_binding_day_and_deficit() -> None:
    out = build(_req(avail=[60] + [0] * 6, locked=[30] + [0] * 6, slots=[_slot("a")]))
    b = out["data"]["binding"][0]
    assert (b["day"], b["deficit"]) == (0, 15)
    assert "deficit 15" in out["reasons"][0]


def test_impossible_locked_minutes_raise_value_error() -> None:
    with pytest.raises(ScheduleInputError) as ei:
        build(_req(avail=[30] * 7, locked=[31] + [0] * 6))
    assert isinstance(ei.value, ValueError)


@pytest.mark.parametrize(
    "bad",
    [{"week_start": "2026-12-15"}, {"objectives": ["muscle_gain"]}],
)
def test_bad_input_rejected(bad) -> None:
    with pytest.raises(ValueError):
        build({**_req(), **bad})


def test_duplicate_ids_and_slot_cap() -> None:
    with pytest.raises(ScheduleInputError):
        build(_req(slots=[_slot("a"), _slot("a")]))
    with pytest.raises(ValidationError):
        build(_req(slots=[_slot(f"s{i}") for i in range(13)]))


def test_max_slots_enumerates_4096_deterministically() -> None:
    slots = [_slot(f"s{i:02d}", day=i % 7, kind="mobility", minutes=10) for i in range(12)]
    req = _req(avail=[1440] * 7, slots=slots)
    a, b = build(req), build(dict(req, optional_slots=list(reversed(slots))))
    assert a["data"]["subsets_enumerated"] == schedules.MAX_SUBSETS
    assert a["data"]["frontier"] == b["data"]["frontier"]


def test_one_more_hour_shows_newly_feasible_only_when_valid() -> None:
    slots = [_slot("a"), _slot("b")]
    base = _req(avail=[60] + [0] * 6, slots=slots)
    out = build(dict(base, one_more_hour={"day": 0, "candidate_slot_ids": ["a", "b"]}))
    extra = out["data"]["one_more_hour"]
    assert extra["newly_feasible"] == [
        {"slot_ids": ["a", "b"], "axes": extra["newly_feasible"][0]["axes"]}
    ]
    with pytest.raises(ScheduleInputError):
        build(
            dict(
                base,
                available_minutes=[1440] + [0] * 6,
                one_more_hour={"day": 0, "candidate_slot_ids": ["a"]},
            )
        )
    with pytest.raises(ScheduleInputError):
        build(dict(base, one_more_hour={"day": 0, "candidate_slot_ids": ["zzz"]}))


def test_unrepresentable_obligations_disable_suggestion() -> None:
    out = build(_req(slots=[_slot("a")], obligations_unrepresentable=True))
    assert out["data"]["protocol_compatibility"] == "unknown"
    assert out["data"]["suggestion_enabled"] is False


def test_adjacent_court_lift_counted_and_envelope_keys() -> None:
    out = build(_req(slots=[_slot("l", day=0), _slot("c", day=1, kind="court")]))
    assert set(out) == {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"}
    both = [o for o in _opts(out) if o["slot_ids"] == ["c", "l"]]
    assert both and both[0]["adjacent_court_lift_pairs"] == 1


def _opts(out):
    return [o for row in out["data"]["frontier"] for o in row["options"]]


def test_no_database_writes(conn) -> None:
    conn.execute("INSERT INTO hevy_exercise_templates (id, title) VALUES ('t1', 'Squat')")
    tables = [r[0] for r in conn.execute("SHOW TABLES").fetchall()]
    before = {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone() for t in tables}
    out = build(_req(slots=[_slot("a", template_id="t1"), _slot("b", template_id="nope")]), conn)
    after = {t: conn.execute(f'SELECT count(*) FROM "{t}"').fetchone() for t in tables}
    assert before == after
    assert out["data"]["templates"]["verified"] == ["t1"]
    assert out["data"]["templates"]["unverified"] == ["nope"]
    assert out["data"]["weekly_capacity_context"]["available"] is False
    assert date.fromisoformat(out["as_of"])


def test_route_maps_input_errors_to_422(conn, monkeypatch) -> None:
    import pytest
    from fastapi import HTTPException

    from shc.api.routers import research as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn)
    body = schedules.SchedulePreviewIn(
        week_start=date(2026, 12, 14),
        available_minutes=[30, 60, 60, 60, 60, 60, 60],
        locked_minutes=[45, 0, 0, 0, 0, 0, 0],
        optional_slots=[],
        objectives=["lift_days"],
    )
    with pytest.raises(HTTPException) as exc:
        router.schedules_preview(body)
    assert exc.value.status_code == 422
