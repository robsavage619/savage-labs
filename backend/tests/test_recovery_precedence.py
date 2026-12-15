"""Recovery outranks the minimum-effective-volume floor: an under-recovered muscle never gains sets.

Soreness at or above ``SORENESS_BLOCK`` is a coaching heuristic, not a measured threshold. The
invariant is checked on the final prescription, after every modifier. A deload keeps its own
rules and is outside it.
"""

from __future__ import annotations

import itertools
from typing import Any

import pytest

from shc.training import autoregulation as ar

_BASE: dict[str, Any] = {
    "muscle": "chest",
    "mev": 6,
    "mav": 12,
    "mrv": 18,
    "conditioning_acwr": None,
}


def run(**kw: Any) -> ar.MusclePrescription:
    return ar._decide(**{**_BASE, **kw})


# (perf, current, soreness) -> expected target
MATRIX = {
    "regressing_below_mev_recovered_builds": ((1, 3, 0.0), 6),
    "regressing_below_mev_under_recovered_holds": ((1, 3, 3.0), 3),
    "regressing_below_mev_at_threshold_holds": ((1, 3, ar.SORENESS_BLOCK), 3),
    "regressing_above_mev_under_recovered_still_cuts": ((1, 10, 3.0), 8),
    "progressing_below_mev_under_recovered_holds": ((4, 3, 3.0), 3),
    "stalled_below_mev_under_recovered_holds": ((3, 3, 3.0), 3),
}


@pytest.mark.parametrize("phase", ["build", "cut"])
@pytest.mark.parametrize("name", sorted(MATRIX))
def test_conflict_matrix(name: str, phase: str) -> None:
    (perf, cur, sor), target = MATRIX[name]
    assert run(perf=perf, current=cur, soreness=sor, phase=phase).target_sets == target


def test_emphasis_muscle_under_recovered_does_not_gain() -> None:
    rx = run(perf=1, current=3, soreness=3.0, emphasis=True)
    assert rx.target_sets <= 3


def test_under_recovered_never_gains_sets_over_the_whole_grid() -> None:
    grid = itertools.product(
        ["chest", "quads", "glutes"], [0, 2, 3, 6, 9, 12, 18, 20], [None, 1, 2, 3, 4, 5],
        [ar.SORENESS_BLOCK, 3.0], [None, 2.0], ["grow", "maintain"], [False, True],
        ["build", "cut"], [0.0, 0.3], [1.0, 0.6], [False, True], [None, 0.4],
    )  # fmt: skip
    for m, cur, perf, sor, cond, tier, emph, ph, conf, rpef, hr, acc in grid:
        rx = ar._decide(m, cur, 6, 12, 18, perf, sor, cond, tier=tier, emphasis=emph, phase=ph,
                        confidence=conf, scored_weeks=10, rpe_factor=rpef, rpe_headroom=hr,
                        accuracy=acc)  # fmt: skip
        assert rx.target_sets <= cur, (m, cur, perf, sor, cond, tier, emph, ph, rx)
