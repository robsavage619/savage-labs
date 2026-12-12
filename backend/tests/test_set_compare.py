"""Set by set: paired reps, honest mismatches, unknown set type, synthetic data only."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time

import pytest

from shc import set_compare as sc

TODAY = date(2026, 12, 12)
LB = 0.45359237
BENCH = "Incline Bench Press (Barbell)"


def _add(
    conn,
    day: date,
    name: str,
    sets: list[tuple[float, int, float | None]],
    *,
    ex_index: int | None = 0,
    superset: str | None = None,
    template: str | None = "T1",
    source: str = "hevy",
    warmups: int = 0,
    wid: str | None = None,
) -> str:
    wid = wid or str(uuid.uuid4())
    if not conn.execute("SELECT 1 FROM workouts WHERE id = ?", [wid]).fetchone():
        conn.execute(
            "INSERT INTO workouts (id, source, started_at, kind, content_hash) VALUES (?, ?, ?, 'strength', ?)",
            [wid, source, datetime.combine(day, time(12, 0)), wid],
        )
    for i, (lbs, reps, rpe) in enumerate(sets):
        sid = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, rpe, is_warmup, "
            "content_hash, exercise_template_id, superset_id, exercise_index) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                sid,
                wid,
                name,
                i,
                reps,
                lbs * LB,
                rpe,
                i < warmups,
                sid,
                template,
                superset,
                ex_index,
            ],
        )
    return wid


def _two(conn, a_sets, b_sets, **kw) -> None:
    _add(conn, date(2026, 11, 10), BENCH, a_sets, **kw)
    _add(conn, date(2026, 11, 25), BENCH, b_sets, **kw)


def _s(reps: list[int], rpe: float | None = 8.0, lbs: float = 270.0):
    return [(lbs, r, rpe) for r in reps]


def test_same_first_set_one_different_later_rep(conn) -> None:
    _two(conn, _s([8, 7, 7]), _s([8, 7, 6]))
    out = sc.build(conn, today=TODAY)
    c = out["data"]["comparison"]
    assert out["status"] == "descriptive" and c["selected_by"].startswith("latest comparable")
    assert [r["n"] for r in c["table"]] == [1, 2, 3]
    assert c["a"]["date"] == "2026-11-10" and c["b"]["date"] == "2026-11-25"
    assert (c["a"]["total_reps"], c["b"]["total_reps"]) == (22, 21)
    assert (c["a"]["final_minus_first"], c["b"]["final_minus_first"]) == (-1, -2)
    assert "differ on 1 of 3 paired sets (set 3: 7 then 6 reps)" in c["sentence"]
    assert "describes these two sessions only" in c["sentence"]
    assert c["warnings"] == []


def test_two_versus_three_sets_is_not_a_default_pair_and_never_zero(conn) -> None:
    _add(conn, date(2026, 11, 10), BENCH, _s([8, 7]))
    _add(conn, date(2026, 11, 25), BENCH, _s([8, 7, 6]))
    out = sc.build(conn, today=TODAY)
    assert out["data"]["comparison"] is None and out["status"] == "insufficient"
    assert "single-session history" in out["reasons"][0]
    ids = [s["id"] for s in out["data"]["sessions"]]
    pair = sc.build(conn, a=ids[1], b=ids[0], today=TODAY)["data"]["comparison"]
    assert pair["table"][2]["a"] is None and pair["table"][2]["b"]["reps"] == 6
    assert any("Unequal set counts (2 vs 3)" in w for w in pair["warnings"])
    assert "1 set(s) have no counterpart" in pair["sentence"]


def test_mixed_weights_split_into_exact_load_groups(conn) -> None:
    _add(conn, date(2026, 11, 10), BENCH, _s([8, 8], lbs=265.0) + _s([6, 5], lbs=275.0))
    _add(conn, date(2026, 11, 25), BENCH, _s([9, 8], lbs=265.0) + _s([6, 6], lbs=275.0))
    out = sc.build(conn, today=TODAY)
    d = out["data"]
    assert [x["label"] for x in d["loads"]] == ["275.0 lb", "265.0 lb"]
    assert d["comparison"]["a"]["load_lbs"] == d["comparison"]["b"]["load_lbs"]
    other = sc.build(conn, load=d["loads"][1]["load_key"], today=TODAY)["data"]["comparison"]
    assert other["a"]["load_lbs"] == other["b"]["load_lbs"] == 265.0
    assert {len(other["a"]["sets"]), len(other["b"]["sets"])} == {2}


def test_single_set_at_a_load_is_not_eligible(conn) -> None:
    _add(conn, date(2026, 11, 10), BENCH, _s([8, 8], lbs=265.0) + _s([6], lbs=275.0))
    out = sc.build(conn, today=TODAY)
    assert [r["load_lbs"] for r in out["data"]["sessions"]] == [265.0]


def test_missing_rpe_stays_missing_and_warns(conn) -> None:
    _two(conn, _s([8, 7], rpe=None), _s([8, 7], rpe=8.0))
    c = sc.build(conn, today=TODAY)["data"]["comparison"]
    assert c["a"]["sets"][0]["rpe"] is None
    assert any("Session A: RPE missing" in w for w in c["warnings"])


def test_substitution_with_different_equipment_is_not_defaulted(conn) -> None:
    _add(conn, date(2026, 11, 10), BENCH, _s([8, 7, 7]), template="BARBELL")
    _add(conn, date(2026, 11, 25), BENCH, _s([8, 7, 7]), template="SMITH")
    out = sc.build(conn, today=TODAY)
    assert out["data"]["comparison"] is None
    ids = [s["id"] for s in out["data"]["sessions"]]
    forced = sc.build(conn, a=ids[1], b=ids[0], today=TODAY)["data"]["comparison"]
    assert any("Different equipment" in w for w in forced["warnings"])


def test_left_and_right_are_separate_movements(conn) -> None:
    for side in ("Left", "Right"):
        for day in (date(2026, 11, 10), date(2026, 11, 25)):
            _add(
                conn,
                day,
                f"Single Arm Row (Dumbbell) ({side})",
                _s([10, 9], lbs=40.0),
                template=side,
            )
    out = sc.build(conn, movement=None, today=TODAY)
    labels = {m["label"] for m in out["data"]["movements"]}
    assert {"Single Arm Row (Dumbbell) (Left)", "Single Arm Row (Dumbbell) (Right)"} <= labels
    left = sc.build(
        conn,
        movement=next(m["id"] for m in out["data"]["movements"] if "Left" in m["label"]),
        today=TODAY,
    )
    assert {s["side"] for s in left["data"]["sessions"]} == {"left"}


def test_late_position_does_not_pair_with_early(conn) -> None:
    _add(conn, date(2026, 11, 10), BENCH, _s([8, 7, 7]), ex_index=0)
    _add(conn, date(2026, 11, 25), BENCH, _s([8, 7, 6]), ex_index=5)
    out = sc.build(conn, today=TODAY)
    assert out["data"]["comparison"] is None
    ids = [s["id"] for s in out["data"]["sessions"]]
    forced = sc.build(conn, a=ids[1], b=ids[0], today=TODAY)["data"]["comparison"]
    assert (forced["a"]["bucket"], forced["b"]["bucket"]) == ("early", "late")
    assert any("Different exercise position" in w for w in forced["warnings"])


def test_unknown_exercise_position_is_never_defaulted(conn) -> None:
    _two(conn, _s([8, 7]), _s([8, 7]), ex_index=None)
    out = sc.build(conn, today=TODAY)
    assert out["data"]["comparison"] is None
    assert out["counts"]["missing"]["exercise_index"] == 4


def test_one_eligible_day_shows_single_session_history(conn) -> None:
    _add(conn, date(2026, 11, 25), BENCH, _s([8, 7, 6]))
    out = sc.build(conn, today=TODAY)
    assert out["status"] == "insufficient" and out["data"]["comparison"] is None
    assert (
        len(out["data"]["sessions"]) == 1 and out["data"]["sessions"][0]["final_minus_first"] == -2
    )


def test_superset_mismatch_blocks_default_and_warns(conn) -> None:
    _add(conn, date(2026, 11, 10), BENCH, _s([8, 7, 7]), superset=None)
    _add(conn, date(2026, 11, 25), BENCH, _s([8, 7, 7]), superset="1")
    out = sc.build(conn, today=TODAY)
    assert out["data"]["comparison"] is None
    ids = [s["id"] for s in out["data"]["sessions"]]
    forced = sc.build(conn, a=ids[1], b=ids[0], today=TODAY)["data"]["comparison"]
    assert any("superset" in w for w in forced["warnings"])


def test_warmups_and_other_sources_are_excluded_and_counted(conn) -> None:
    _add(conn, date(2026, 11, 10), BENCH, [(135.0, 12, 5.0), *_s([8, 7])], warmups=1)
    _add(conn, date(2026, 11, 25), BENCH, _s([8, 7]))
    _add(conn, date(2026, 11, 26), "Lat Pulldown (Cable)", _s([10, 10], lbs=100.0), source="fitbod")
    out = sc.build(conn, today=TODAY)
    assert out["counts"]["excluded_by_reason"]["warmup"] == 1
    assert out["counts"]["excluded_by_reason"]["non_hevy_source"] == 2
    assert [len(s["sets"]) for s in out["data"]["sessions"]] == [2, 2]


def test_set_type_is_reported_unknown_not_guessed(conn) -> None:
    _two(conn, _s([8, 7]), _s([8, 7]))
    d = sc.build(conn, today=TODAY)["data"]
    assert d["ingest_audit"]["set_type_known"] is False
    assert "failure" in d["ingest_audit"]["set_type"]
    assert {s["set_type"] for r in d["comparison"]["table"] for s in (r["a"], r["b"]) if s} == {
        "not warm-up"
    }


def test_unknown_or_mismatched_explicit_ids_raise(conn) -> None:
    _two(conn, _s([8, 7]), _s([8, 7]))
    with pytest.raises(ValueError):
        sc.build(conn, a="nope", b="nada", today=TODAY)
    _add(conn, date(2026, 11, 12), BENCH, _s([8, 7], lbs=250.0))
    ids = {s["load_lbs"]: s["id"] for s in sc.build(conn, today=TODAY)["data"]["sessions"]}
    out = sc.build(conn, load=270.0 * LB, today=TODAY)["data"]["sessions"]
    other = sc.build(conn, load=250.0 * LB, today=TODAY)["data"]["sessions"][0]["id"]
    with pytest.raises(ValueError, match="exact load"):
        sc.build(conn, a=other, b=out[0]["id"], today=TODAY)
    assert ids


def test_default_pair_is_chosen_by_date_not_by_size_of_drop(conn) -> None:
    _add(conn, date(2026, 10, 1), BENCH, _s([12, 4]))  # a dramatic drop, older
    _add(conn, date(2026, 11, 10), BENCH, _s([8, 8]))
    _add(conn, date(2026, 11, 25), BENCH, _s([8, 7]))
    c = sc.build(conn, today=TODAY)["data"]["comparison"]
    assert (c["a"]["date"], c["b"]["date"]) == ("2026-11-10", "2026-11-25")


def test_no_writes_and_envelope(conn) -> None:
    _two(conn, _s([8, 7]), _s([8, 7]))
    before = conn.execute("SELECT count(*) FROM workout_sets").fetchone()[0]
    out = sc.build(conn, today=TODAY)
    assert conn.execute("SELECT count(*) FROM workout_sets").fetchone()[0] == before
    assert set(out) == {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"}
    assert sc.build(conn, today=TODAY)["data"] == out["data"]


def test_default_movement_prefers_one_with_a_comparable_pair(conn) -> None:
    _add(conn, date(2026, 11, 10), BENCH, _s([8, 7]))
    _add(conn, date(2026, 11, 25), BENCH, _s([8, 7]))
    _add(conn, date(2026, 12, 5), "Lat Pulldown (Cable)", _s([10, 10], lbs=100.0), template="LP")
    out = sc.build(conn, today=TODAY)
    assert out["data"]["comparison"] is not None
    assert out["data"]["movements"][0]["label"] == "Lat Pulldown (Cable)"


def test_route_returns_envelope_and_422_on_bad_pair(conn, monkeypatch) -> None:
    import pytest
    from fastapi import HTTPException

    from shc.api.routers import set_compare as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    out = router.set_compare_route(movement=None, load=None, a=None, b=None)
    assert isinstance(out, dict)
    with pytest.raises(HTTPException) as exc:
        router.set_compare_route(movement=None, load=None, a="only-one", b=None)
    assert exc.value.status_code == 422
