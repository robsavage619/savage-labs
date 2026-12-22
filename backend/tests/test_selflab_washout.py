"""Washout: outcomes too close to the other arm are left out of scoring and sizing."""

from __future__ import annotations

import random
from datetime import date, timedelta

import pytest

from shc import selflab

START = date(2025, 1, 1)


def _study(conn, washout_hours: int) -> str:
    conn.execute(
        "INSERT INTO experiments (slug, hypothesis, manipulated, condition_a, condition_b, "
        "outcome_metric, design, min_per_arm, min_effect, washout_hours, started_on) "
        "VALUES ('w', 'h', 'm', 'a', 'b', 'deep_sleep_min', 'randomized_alternating', "
        "3, 2.0, ?, ?)",
        [washout_hours, START.isoformat()],
    )
    exp = selflab.load(conn, "w")
    assert exp is not None
    return exp.id


def _log(conn, exp_id: str, i: int, arm: str, value: float | None, adhered: bool | None = True):
    conn.execute(
        "INSERT INTO experiment_log (experiment_id, day, assigned_arm, adhered, outcome_value) "
        "VALUES (?, ?, ?, ?, ?)",
        [exp_id, (START + timedelta(days=i)).isoformat(), arm, adhered, value],
    )


def _blocks(conn, exp_id: str) -> None:
    """Five A days then five B days; the first B day still carries A's level."""
    for i, v in enumerate([10, 11, 9, 10, 10]):
        _log(conn, exp_id, i, "A", v)
    for i, v in enumerate([10, 20, 21, 19, 20], start=5):
        _log(conn, exp_id, i, "B", v)


@pytest.mark.parametrize(
    ("hours", "n_b", "dropped"),
    [(0, 5, 0), (12, 5, 0), (24, 5, 0), (25, 4, 1), (48, 4, 1), (72, 3, 2)],
)
def test_score_drops_days_inside_the_window(conn, hours, n_b, dropped) -> None:
    exp_id = _study(conn, hours)
    _blocks(conn, exp_id)
    r = selflab.score(conn, exp_id)
    assert (r["n_a"], r["n_b"], r["n_washout"]) == (5, n_b, dropped)
    assert ("washout" in r["summary"]) is (dropped > 0)


def test_washout_removes_the_carryover_from_the_effect(conn) -> None:
    exp_id = _study(conn, 48)
    _blocks(conn, exp_id)
    assert selflab.score(conn, exp_id)["effect"] == pytest.approx(10.0)


def test_unmeasured_other_arm_day_still_counts_as_exposure(conn) -> None:
    exp_id = _study(conn, 48)
    _log(conn, exp_id, 0, "A", None)
    _log(conn, exp_id, 1, "B", 20)
    r = selflab.score(conn, exp_id)
    assert (r["n_b"], r["n_washout"]) == (0, 1)


@pytest.mark.parametrize("adhered", [False, None])
def test_day_with_unknown_exposure_is_not_clean(conn, adhered) -> None:
    exp_id = _study(conn, 48)
    _log(conn, exp_id, 0, "B", 20, adhered)
    _log(conn, exp_id, 1, "B", 20)
    r = selflab.score(conn, exp_id)
    assert (r["n_b"], r["n_washout"]) == (0, 1)


def test_power_estimate_counts_only_clean_days(conn) -> None:
    exp_id = _study(conn, 48)
    _blocks(conn, exp_id)
    exp = selflab.load(conn, exp_id)
    assert exp is not None
    power = selflab.power_estimate(conn, exp)
    assert power is not None and power["have"] == {"A": 5, "B": 4}


def _nights(conn) -> None:
    rng = random.Random(1)
    for k in range(1, 171):
        d = (date.today() - timedelta(days=k)).isoformat()
        conn.execute(
            "INSERT INTO sleep (id, source, night_date, content_hash, sws_min, is_nap) "
            "VALUES (?, 'whoop', ?, ?, ?, FALSE)",
            [f"s{k}", d, f"s{k}", 80 + rng.gauss(0, 3)],
        )


def _gate(conn, hours: int) -> dict:
    gate = selflab.placebo_gate(
        conn,
        slug="w",
        outcome_metric="deep_sleep_min",
        min_effect=1.0,
        design="randomized_alternating",
        washout_hours=hours,
    )
    assert gate is not None
    return gate


def test_registration_sizes_the_study_on_the_days_washout_leaves(conn) -> None:
    _nights(conn)
    none, day, two = _gate(conn, 0), _gate(conn, 24), _gate(conn, 48)
    assert day == none
    # Blocks of two: the previous day shares a day's arm only across a block edge,
    # and then half the time, so a quarter of days survive.
    assert two["days_to_answer"] == pytest.approx(4 * none["days_to_answer"], rel=0.1)


def test_washout_that_no_day_survives_is_refused(conn) -> None:
    _nights(conn)
    selflab._check_answerable(
        conn, outcome_metric="deep_sleep_min", min_effect=6.0, design="randomized_alternating"
    )
    with pytest.raises(ValueError, match="96h washout leaves no usable days"):
        selflab._check_answerable(
            conn,
            outcome_metric="deep_sleep_min",
            min_effect=6.0,
            design="randomized_alternating",
            washout_hours=96,
        )


def test_negative_washout_is_refused(conn) -> None:
    with pytest.raises(ValueError, match="washout_hours"):
        selflab.preregister(
            conn,
            slug="w",
            hypothesis="h",
            manipulated="m",
            condition_a="a",
            condition_b="b",
            outcome_metric="deep_sleep_min",
            min_effect=6.0,
            washout_hours=-1,
        )
