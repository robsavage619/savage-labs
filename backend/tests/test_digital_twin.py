from __future__ import annotations

from datetime import date, timedelta

import pytest
from pydantic import ValidationError

from shc import digital_twin as dt

MON = date(2026, 12, 7)
TODAY = date(2026, 12, 12)


def _slot(sid: str, day: int, kind: str, minutes: int) -> dict:
    return {"id": sid, "day": day, "kind": kind, "minutes": minutes}


def _week(avail, locked, slots, selected) -> dict:
    return {
        "available_minutes": avail,
        "locked_minutes": locked,
        "optional_slots": slots,
        "selected_slot_ids": selected,
    }


def _req(base: dict, alts: list[dict] | None = None, horizon: int = 12, **arm) -> dict:
    return {
        "week_start": str(MON),
        "horizon_weeks": horizon,
        "baseline": {"label": "now", "week": base, **arm},
        "alternatives": [{"label": f"alt{i}", **a} for i, a in enumerate(alts or [])],
    }


ROOMY = _week(
    [120] * 7, [60] * 7, [_slot("lift", 0, "lift", 60), _slot("walk", 2, "cardio", 30)], ["lift"]
)


def test_removing_one_lift_a_week_frees_720_minutes_over_12_weeks() -> None:
    drop = dict(ROOMY, selected_slot_ids=[])
    out = dt.build(_req(ROOMY, [{"week": drop}]), None, TODAY)
    d = out["data"]["alternatives"][0]["delta_vs_baseline"]
    assert d["free_minutes"] == 720 and d["selected_minutes"] == -720 and d["lift_days"] == -12
    assert out["data"]["baseline"]["totals"]["committed_minutes"] == 12 * 420


def test_sleep_opportunity_needs_255_more_per_week_and_is_never_silently_resolved() -> None:
    tight = _week(
        [120, 60, 60, 60, 60, 60, 60],
        [60] * 7,
        [_slot("lift", 0, "lift", 60)]
        + [_slot(f"s{d}", d, "sleep_opportunity", 45) for d in range(7)],
        ["lift"],
    )
    sleep = dict(tight, selected_slot_ids=[f"s{d}" for d in range(7)])
    out = dt.build(_req(tight, [{"week": sleep}]), None, TODAY)
    alt = out["data"]["alternatives"][0]
    assert alt["shortfall_per_week"] == [255]
    assert alt["totals"] is None and alt["delta_vs_baseline"] is None
    assert len(alt["unavailable_weeks"]) == 12 and "no complete total" in alt["reason"]
    assert out["data"]["baseline"]["totals"] is not None  # the baseline itself still fits


def test_identical_alternatives_have_zero_delta() -> None:
    out = dt.build(_req(ROOMY, [{"week": ROOMY}, {"week": ROOMY}], horizon=4), None, TODAY)
    for alt in out["data"]["alternatives"]:
        d = alt["delta_vs_baseline"]
        assert all(v == 0 for k, v in d.items() if k != "minutes_by_kind")
        assert all(v == 0 for v in d["minutes_by_kind"].values())


def test_one_unavailable_week_withholds_the_total() -> None:
    bad = _week([120] * 7, [60] * 7, [_slot("big", 0, "lift", 90)], ["big"])
    out = dt.build(
        _req(ROOMY, [{"week": ROOMY, "overrides": [{"week": 3, "replacement": bad}]}], 4),
        None,
        TODAY,
    )
    alt = out["data"]["alternatives"][0]
    assert alt["unavailable_weeks"] == [3] and alt["totals"] is None
    assert "week 3" in alt["reason"] and "deficit 30" in alt["reason"]


def test_cross_week_sunday_monday_adjacency_counts() -> None:
    w = _week(
        [200] * 7,
        [0] * 7,
        [_slot("c", 6, "court", 60), _slot("l", 0, "lift", 60)],
        ["c", "l"],
    )
    totals = dt.build(_req(w, horizon=3), None, TODAY)["data"]["baseline"]["totals"]
    assert totals["adjacent_court_lift_pairs"] == 2  # Sun->Mon after week 1 and week 2


@pytest.mark.parametrize(
    "mutate",
    [
        lambda r: r["baseline"].update(overrides=[{"week": 2, "replacement": ROOMY}] * 2),
        lambda r: r["baseline"].update(overrides=[{"week": 9, "replacement": ROOMY}]),
        lambda r: r.update(week_start="2026-12-08"),
        lambda r: r["alternatives"].append({"label": "now", "week": ROOMY}),
    ],
)
def test_ambiguous_or_invalid_requests_are_rejected(mutate) -> None:
    r = _req(ROOMY, [{"week": ROOMY}], horizon=4)
    mutate(r)
    with pytest.raises(dt.TwinInputError):
        dt.build(r, None, TODAY)


def test_alternative_cannot_change_locked_commitments() -> None:
    other = dict(ROOMY, locked_minutes=[30] + [60] * 6)
    with pytest.raises(dt.TwinInputError, match="locked"):
        dt.build(_req(ROOMY, [{"week": other}], 2), None, TODAY)


def test_bounds_are_enforced_by_the_model() -> None:
    for h in (0, 13):
        with pytest.raises(ValidationError):
            dt.TwinPreviewIn.model_validate(_req(ROOMY, horizon=h))
    with pytest.raises(ValidationError):
        dt.TwinPreviewIn.model_validate(_req(ROOMY, [{"week": ROOMY}] * 3))
    dt.TwinPreviewIn.model_validate(_req(ROOMY, [{"week": ROOMY}] * 2, horizon=12))


def _hist(n: int, lift_days: int = 3) -> list[dict]:
    return [
        {
            "start": date(2026, 1, 5) + timedelta(days=7 * i),
            "lift_days": lift_days,
            "lift_ok": True,
            "era": "whoop",
            "completion": 70.0 + i,
            "hrv": 55.0 + i,
        }
        for i in range(n)
    ]


def test_seven_compatible_weeks_give_no_estimate_and_eight_a_descriptive_summary() -> None:
    seven = dt.analogues(_hist(7), 3)
    assert seven["weeks"] == 7
    assert all(
        o["summary"] is None and "needs >= 8" in o["reason"] for o in seven["outcomes"].values()
    )
    eight = dt.analogues(_hist(8), 3)
    s = eight["outcomes"]["completion"]["summary"]
    assert s["median"] == 73.5 and s["q1"] < s["median"] < s["q3"]
    assert "not a prediction" in s["note"]
    assert eight["date_range"] == ["2026-01-05", "2026-02-23"]


def test_analogues_stay_inside_support_and_never_match_court() -> None:
    out = dt.analogues(_hist(10), 6)
    assert out["weeks"] == 0 and "outside the observed support" in out["reason"]
    ok = dt.analogues(_hist(10), 3)
    assert any("court minutes" in x for x in ok["not_matched"])
    assert ok["matched_on"] == ["logged lifting days"]


def test_era_mismatch_is_not_matched() -> None:
    h = _hist(9) + [dict(x, era="apple") for x in _hist(8)]
    out = dt.analogues(h, 3)
    assert out["era"] == "apple" and out["weeks"] == 8


def test_tier_c_is_blocked_with_no_synthetic_effect(conn) -> None:
    out = dt.build(_req(ROOMY, [{"week": ROOMY}], 2), conn, TODAY)
    c = out["data"]["tier_c"]
    assert c["status"] == "blocked" and c["forecast"] is None and c["effect"] is None
    assert len(c["missing_requirements"]) >= 5
    for arm in [out["data"]["baseline"], *out["data"]["alternatives"]]:
        assert arm["readiness"]["status"] == "unknown"
    text = str(out).lower()
    assert "green" not in text and "recovered" not in text


def _total_rows(conn) -> int:
    names = [
        r[0]
        for r in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' AND table_type = 'BASE TABLE'"
        ).fetchall()
    ]
    return sum(conn.execute(f'SELECT count(*) FROM "{n}"').fetchone()[0] for n in names)


def test_preview_writes_nothing_and_envelope_is_common(conn) -> None:
    before = _total_rows(conn)
    out = dt.build(_req(ROOMY, [{"week": dict(ROOMY, selected_slot_ids=[])}]), conn, TODAY)
    assert _total_rows(conn) == before
    assert set(out) == {"as_of", "generated_at", "status", "reasons", "sources", "counts", "data"}
    assert out["status"] == "descriptive"
    assert out["data"]["baseline"]["analogues"][0]["weeks"] == 0  # empty history is honest


def test_output_is_deterministic() -> None:
    a = dt.build(_req(ROOMY, [{"week": ROOMY}], 3), None, TODAY)
    b = dt.build(_req(ROOMY, [{"week": ROOMY}], 3), None, TODAY)
    assert a["data"] == b["data"]


def test_sources_include_history_weeks_and_shadow_coverage_is_read(conn) -> None:
    with_db = dt.build(_req(ROOMY, horizon=2), conn, TODAY)
    keys = [s["key"] for s in with_db["sources"]]
    assert keys == ["history_weeks", "request"]
    hist = with_db["sources"][0]
    assert hist["valid_dates"] == 0 and hist["first_date"] is None
    cov = with_db["data"]["tier_c"]["shadow_ledger"]["coverage"]
    assert cov == {"issued": 0, "paired": 0}
    no_db = dt.build(_req(ROOMY, horizon=2), None, TODAY)
    assert no_db["sources"][0]["valid_dates"] == 0
    assert no_db["data"]["tier_c"]["shadow_ledger"] == {"available": False}
