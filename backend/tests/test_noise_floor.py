"""Guards for the personal noise floor (`shc.stats.noise_floor`).

The failure this module exists to prevent is a dashboard manufacturing a trend:
rendering "improving" or "declining" for a delta the subject's own series cannot
resolve. Every test below is about refusing to answer when the data can't.
"""

from __future__ import annotations

import random

import pytest

from shc.stats import change_band, classify_change, swc


def test_flat_baseline_gives_a_zero_floor_not_a_missing_one():
    """0.0 is an answer — any movement is outside the noise. `if swc` erases it."""
    assert swc([100.0] * 10) == 0.0
    assert swc([100.0] * 10) is not None


def test_short_window_refuses_rather_than_guessing():
    assert swc([1.0, 2.0, 3.0]) is None
    assert swc([]) is None
    assert swc([1.0] * 7) is not None  # exactly at the minimum


def test_swc_is_half_the_sample_sd():
    # SD of 1..5 (sample, n-1) is sqrt(2.5) = 1.5811; half is 0.7906.
    assert swc([1.0, 2.0, 3.0, 4.0, 5.0, 3.0, 3.0]) == pytest.approx(
        0.5 * (sum((x - 3.0) ** 2 for x in [1, 2, 3, 4, 5, 3, 3]) / 6) ** 0.5
    )


def test_a_change_inside_the_floor_reports_flat_whatever_its_sign():
    noisy = [100.0, 104.0, 96.0, 102.0, 98.0, 103.0, 97.0, 101.0, 99.0, 100.0]
    up = classify_change(101.0, noisy, n_value=1)
    down = classify_change(99.0, noisy, n_value=1)
    assert up.within_noise is True and up.direction == "flat"
    assert down.within_noise is True and down.direction == "flat"
    # The arithmetic is still reported — it is the VERDICT that is withheld.
    assert up.delta is not None and up.delta > 0


def test_a_change_outside_the_floor_keeps_its_direction():
    v = classify_change(160.0, [100.0] * 10, n_value=1)
    assert v.within_noise is False
    assert v.direction == "up"
    v = classify_change(40.0, [100.0] * 10, n_value=1)
    assert v.direction == "down"


def test_unresolvable_inputs_say_unknown_rather_than_flat():
    """Missing data must not masquerade as 'no change'."""
    assert classify_change(None, [100.0] * 10, n_value=1).direction == "unknown"
    assert classify_change(100.0, [], n_value=1).direction == "unknown"
    assert classify_change(100.0, [1.0, 2.0], n_value=1).direction == "unknown"  # window too short
    assert classify_change(100.0, [1.0, 2.0], n_value=1).within_noise is None


def test_payload_shape_is_stable():
    d = classify_change(160.0, [100.0] * 10, n_value=1).as_dict()
    assert set(d) == {"value", "baseline", "delta", "swc", "band", "within_noise", "direction"}


def _moved_share(n_value: int, n_base: int, shift: float = 0.0, sims: int = 4000) -> float:
    rng = random.Random(1)
    moved = 0
    for _ in range(sims):
        base = [rng.gauss(50, 10) for _ in range(n_base)]
        value = sum(rng.gauss(50 + shift, 10) for _ in range(n_value)) / n_value
        moved += classify_change(value, base, n_value=n_value).within_noise is False
    return moved / sims


@pytest.mark.parametrize(("n_value", "n_base"), [(1, 28), (1, 7), (7, 28)])
def test_pure_noise_is_rarely_called_a_change(n_value, n_base):
    """Half an SD alone called about 60% of pure-noise nights a change (audit 2026-12-23)."""
    assert _moved_share(n_value, n_base) < 0.08


def test_a_real_shift_is_still_seen():
    assert _moved_share(7, 28, shift=20.0) > 0.95


def test_band_never_drops_below_the_worthwhile_change():
    base = [90.0, 110.0] * 200
    assert change_band(base, 400) == swc(base)
    assert change_band([1.0, 2.0], 1) is None
