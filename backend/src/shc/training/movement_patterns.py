"""One definition of a hip hinge and of a compound lift, shared by the planner, the session design and the prescriptor."""

from __future__ import annotations

import re

HINGE_PATTERNS = (
    "deadlift",
    "rdl",
    "romanian",
    "good morning",
    "hip hinge",
    "stiff leg",
    "stiff-leg",
    "rack pull",
    "pull through",
    "pull-through",
    "back extension",
    "hyperextension",
    "kettlebell swing",
    "kb swing",
)
"""Hip hinges by name. A hip thrust is deliberately not one: it is a fixed-back bridge."""

COMPOUND_RE = re.compile(
    r"\b(press|squat|deadlift|row|lunge|pull[ -]?up|chin[ -]?up|dip|thrust|clean|snatch|"
    r"good morning|step[ -]?up|pulldown)(e?s)?\b"
)
"""Multi-joint patterns. Whole words only: "press" must not match "pressdown", nor "row" "narrow"."""

NOT_COMPOUND = ("straight arm", "pallof")


def is_hinge(name: str) -> bool:
    """True when the exercise name is a hip-hinge pattern."""
    n = name.lower()
    return any(p in n for p in HINGE_PATTERNS)


def is_compound(name: str) -> bool:
    """True when the exercise name is a multi-joint lift."""
    n = name.lower()
    return bool(COMPOUND_RE.search(n)) and not any(x in n for x in NOT_COMPOUND)
