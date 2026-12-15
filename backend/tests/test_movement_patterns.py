"""One shared hinge and compound definition, checked against the lifts the three callers disagreed on."""

from __future__ import annotations

import pytest

from shc.training import movement_patterns as mp
from shc.training.prescriptor import rep_out_eligible
from shc.training.session_design import is_compound as design_is_compound


@pytest.mark.parametrize(
    "name",
    [
        "Rack Pull",
        "Cable Pull Through",
        "Kettlebell Swing",
        "Back Extension (Machine)",
        "Reverse Hyperextension",
        "Stiff Leg Deadlift (Barbell)",
        "Romanian Deadlift (Dumbbell)",
    ],
)
def test_every_hinge_is_a_hinge_and_never_takes_a_rep_out(name: str) -> None:
    assert mp.is_hinge(name)
    assert not rep_out_eligible(name)


def test_hip_thrust_is_not_a_hinge() -> None:
    assert not mp.is_hinge("Hip Thrust (Barbell)")


def test_pulldowns_are_compound_except_straight_arm() -> None:
    assert mp.is_compound("Lat Pulldown (Band)")
    assert not mp.is_compound("Straight Arm Lat Pulldown (Cable)")
    assert design_is_compound is mp.is_compound


def test_a_band_pulldown_no_longer_takes_a_rep_out_but_a_cable_one_does() -> None:
    assert not rep_out_eligible("Lat Pulldown (Band)")
    assert rep_out_eligible("Lat Pulldown (Cable)")
    assert rep_out_eligible("Straight Arm Lat Pulldown (Cable)")
