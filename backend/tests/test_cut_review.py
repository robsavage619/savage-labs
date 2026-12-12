"""Cut review: matched windows, noise-band verdicts, coverage rules, no fat or muscle claims."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta

from shc import cut_review as cr

TODAY = date(2026, 12, 12)  # a Saturday; recent weeks start Nov 9, baseline Aug 17
LB = 0.45359237
RECENT = [date(2026, 11, 9) + timedelta(days=7 * i) for i in range(4)]
BASE = [date(2026, 8, 17) + timedelta(days=7 * i) for i in range(12)]
JITTER = [0, 2, -2, 1, -1, 2, -2, 1, 0, -1, 1, 0]


def _phase(conn, phase: str = "cut") -> None:
    conn.execute(
        "INSERT INTO athlete_profile (key, value) VALUES ('training_phase', ?) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        [phase],
    )


def _session(conn, day: date, name: str, lbs: float, ex_index: int | None = 0) -> None:
    wid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO workouts (id, source, started_at, kind, content_hash) VALUES (?, 'hevy', ?, 'strength', ?)",
        [wid, datetime.combine(day + timedelta(days=1), time(12, 0)), wid],
    )
    for i in range(3):
        sid = str(uuid.uuid4())
        conn.execute(
            "INSERT INTO workout_sets (id, workout_id, exercise, set_idx, reps, weight_kg, rpe, is_warmup, "
            "content_hash, exercise_index) VALUES (?, ?, ?, ?, 5, ?, 8.0, FALSE, ?, ?)",
            [sid, wid, name, i, lbs * LB, sid, ex_index],
        )


def _lift(conn, name: str, recent: list[float], ex_index: int | None = 0, base_n: int = 12) -> None:
    for w, j in list(zip(BASE, JITTER, strict=True))[:base_n]:
        _session(conn, w, name, 200.0 + j, ex_index)
    for w, v in zip(RECENT, recent, strict=True):
        _session(conn, w, name, v, ex_index)


def _weigh(conn, day: date, lbs: float) -> None:
    conn.execute(
        "INSERT INTO daily_checkin (date, body_weight_kg) VALUES (?, ?) ON CONFLICT (date) DO UPDATE "
        "SET body_weight_kg = EXCLUDED.body_weight_kg",
        [day, lbs * LB],
    )


def _weeks_of_weight(conn, per_week: int, weekly: list[float]) -> None:
    for w, lbs in zip(RECENT, weekly, strict=True):
        for i in range(per_week):
            _weigh(conn, w + timedelta(days=i), lbs + (0.4 if i % 2 else -0.4))


def _waist(conn, day: date, inches: float, source: str = "manual") -> None:
    conn.execute(
        "INSERT INTO measurements (source, metric, ts, value_num, unit, external_id, content_hash) "
        "VALUES (?, 'waist_circumference_cm', ?, ?, 'cm', ?, ?)",
        [
            source,
            datetime.combine(day, time(8, 0)),
            inches * 2.54,
            str(uuid.uuid4()),
            str(uuid.uuid4()),
        ],
    )


def _cardio(conn, day: date, modality: str, mins: int) -> None:
    cid = str(uuid.uuid4())
    conn.execute(
        "INSERT INTO cardio_sessions (id, date, modality, duration_min, content_hash) VALUES (?, ?, ?, ?, ?)",
        [cid, day, modality, mins, cid],
    )


def test_build_phase_hides_everything(conn) -> None:
    _phase(conn, "build")
    out = cr.build(conn, TODAY)
    assert out["data"] == {"phase": "build", "label": "Build", "visible": False}
    assert "applies only in a Performance Cut" in out["reasons"][0]


def test_held_lift_within_its_own_noise_band(conn) -> None:
    _phase(conn)
    _lift(conn, "Incline Press (Barbell)", [201, 199, 200, 202])
    s = cr.build(conn, TODAY)["data"]["strength"]
    lift = s["lifts"][0]
    assert (s["denominator"], s["held"], s["changed"], s["unknown"]) == (1, 1, 0, 0)
    assert lift["verdict"] == "held" and lift["recent_weeks"] == 4 and lift["baseline_weeks"] == 12
    assert lift["noise_band_lbs"] > 0 and not lift["review"]
    assert [x["week"] for x in lift["series"]] == [str(w) for w in RECENT]


def test_two_comparable_weeks_below_the_band_trigger_review_not_a_diagnosis(conn) -> None:
    _phase(conn)
    _lift(conn, "Incline Press (Barbell)", [200, 201, 170, 168])
    d = cr.build(conn, TODAY)["data"]
    lift = d["strength"]["lifts"][0]
    assert lift["verdict"] == "lower" and lift["review"] is True
    assert d["strength"]["changed_lower"] == 1 and d["strength"]["review"] == [
        "Incline Press (Barbell)"
    ]
    assert "never a diagnosis" in d["strength"]["review_text"]
    assert d["decision"]["kind"] == "review" and "effort, order, equipment" in d["decision"]["text"]


def test_a_single_poor_week_is_not_a_review(conn) -> None:
    _phase(conn)
    _lift(conn, "Incline Press (Barbell)", [200, 201, 202, 168])
    lift = cr.build(conn, TODAY)["data"]["strength"]["lifts"][0]
    assert lift["review"] is False


def test_too_few_baseline_weeks_means_no_verdict_not_decline(conn) -> None:
    _phase(conn)
    _lift(conn, "Incline Press (Barbell)", [150, 150, 150, 150], base_n=4)
    s = cr.build(conn, TODAY)["data"]["strength"]
    lift = s["lifts"][0]
    assert lift["verdict"] == "unknown" and "no noise band" in lift["reason"]
    assert (s["held"], s["changed"], s["unknown"]) == (0, 0, 1)


def test_unknown_position_is_excluded_and_modal_position_is_compared(conn) -> None:
    _phase(conn)
    _lift(conn, "Incline Press (Barbell)", [200, 200, 200, 200], ex_index=None)
    s = cr.build(conn, TODAY)["data"]["strength"]
    assert s["lifts"][0]["verdict"] == "unknown" and "position unknown" in s["lifts"][0]["reason"]
    _lift(conn, "Lat Pulldown (Cable)", [200, 200, 200, 200], ex_index=0)
    for w in RECENT[:1]:
        _session(
            conn, w, "Lat Pulldown (Cable)", 90.0, ex_index=5
        )  # a late-position week, not mixed in
    lat = next(
        x
        for x in cr.build(conn, TODAY)["data"]["strength"]["lifts"]
        if x["exercise"].startswith("Lat")
    )
    assert lat["position"] == "early" and lat["verdict"] == "held"
    assert "another position" in lat["note"]


def test_weight_needs_three_weighins_a_week_and_three_covered_weeks(conn) -> None:
    _phase(conn)
    _weeks_of_weight(conn, 2, [230, 229, 228, 227])
    w = cr.build(conn, TODAY)["data"]["weight"]
    assert w["covered_weeks"] == 0 and w["trend"] is None and "needs 3 weeks" in w["trend_status"]
    assert all(r["mean_lbs"] is not None and not r["covered"] for r in w["weeks"])
    _weeks_of_weight(conn, 4, [230, 229, 228, 227])
    w = cr.build(conn, TODAY)["data"]["weight"]
    assert w["covered_weeks"] == 4 and w["trend"]["direction"] in {"lower", "steady"}
    assert w["trend"]["change_lbs"] == -3.0 and w["trend"]["from_week"] == str(RECENT[0])


def test_missing_weight_is_unknown_not_zero(conn) -> None:
    _phase(conn)
    w = cr.build(conn, TODAY)["data"]["weight"]
    assert [r["mean_lbs"] for r in w["weeks"]] == [None] * 4
    assert w["seven_day_average"]["lbs"] is None and w["seven_day_average"]["weighins"] == 0


def test_seven_day_average_is_dated(conn) -> None:
    _phase(conn)
    for i, lbs in enumerate([230.0, 232.0, 231.0]):
        _weigh(conn, TODAY - timedelta(days=i), lbs)
    a = cr.build(conn, TODAY)["data"]["weight"]["seven_day_average"]
    assert a == {"lbs": 231.0, "weighins": 3, "through": str(TODAY), "as_of": str(TODAY)}


def test_waist_uses_only_consistent_tape_readings(conn) -> None:
    _phase(conn)
    _waist(conn, date(2026, 9, 5), 41.0, source="kaiser_summary")
    _waist(conn, date(2026, 11, 1), 40.2)
    _waist(conn, date(2026, 11, 8), 40.0)
    w = cr.build(conn, TODAY)["data"]["waist"]
    assert w["consistent_count"] == 2 and w["excluded_other_source"] == 1 and w["trend"] is None
    _waist(conn, date(2026, 11, 29), 39.6)
    w = cr.build(conn, TODAY)["data"]["waist"]
    assert w["trend"]["change_in"] == -0.6 and w["trend"]["from"] == "2026-11-01"


def test_conditioning_keeps_court_structured_and_unidentified_apart(conn) -> None:
    _phase(conn)
    _cardio(conn, date(2026, 11, 10), "pickleball", 90)
    _cardio(conn, date(2026, 11, 10), "pickleball", 90)  # duplicate entry collapses
    _cardio(conn, date(2026, 11, 17), "pickleball", 60)
    _cardio(conn, date(2026, 11, 18), "activity", 40)
    _cardio(conn, date(2026, 11, 19), "meditation", 20)
    c = cr.build(conn, TODAY)["data"]["conditioning"]
    assert c["court_minutes"] == 150 and c["court_weeks_recorded"] == 2
    assert c["unidentified_minutes"] == 40 and c["structured_aerobic_minutes"] is None
    assert "unknown, not zero" in c["structured_status"] and c["link"] == "/recovery#aerobic-base"
    assert c["configured_reference_min_wk"] == 150 and "pending" in c["configured_reference_note"]
    _cardio(conn, date(2026, 11, 20), "walking", 45)
    c = cr.build(conn, TODAY)["data"]["conditioning"]
    assert c["structured_aerobic_minutes"] == 45 and c["court_minutes"] == 150


def test_decision_is_need_more_by_default_and_hold_when_the_rows_agree(conn) -> None:
    _phase(conn)
    assert cr.build(conn, TODAY)["data"]["decision"]["text"] == "Need more observations"
    for n in ("A", "B", "C"):
        _lift(conn, f"Lift {n}", [200, 201, 199, 200])
    _weeks_of_weight(conn, 4, [234, 231, 228, 225])
    d = cr.build(conn, TODAY)
    dec = d["data"]["decision"]
    assert (
        dec["kind"] == "hold"
        and "Stay the course" in dec["text"]
        and "Waist is not yet verifiable" in dec["text"]
    )
    text = str(d["data"]).lower()
    assert (
        "fat loss" not in dec["text"].lower()
        and "muscle loss" not in text
        and "lost muscle" not in text
    )


def test_envelope_counts_and_no_writes(conn) -> None:
    _phase(conn)
    _lift(conn, "Lift A", [200, 200, 200, 200])
    before = conn.execute("SELECT count(*) FROM workout_sets").fetchone()[0]
    out = cr.build(conn, TODAY)
    assert conn.execute("SELECT count(*) FROM workout_sets").fetchone()[0] == before
    assert set(out) == {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"}
    assert out["counts"]["raw"] == 1 and out["counts"]["eligible"] == 1
    assert cr.build(conn, TODAY)["data"] == out["data"]


def test_route_returns_envelope(conn, monkeypatch) -> None:
    from shc.api.routers import set_compare as router

    monkeypatch.setattr(router, "get_read_conn", lambda: conn.cursor())
    out = router.get_cut_review()
    assert {"status", "data"} <= set(out)
