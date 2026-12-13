"""Inside one session: movement order, droppable work, and shortened variants (P2 step 7).

Pure and deterministic. Order is a ranking, not a score: the held benchmark first when it is
eligible, then time-sensitive compatible work, then compounds, then priority isolations that
cannot impair a later protected movement, then the remaining accessories, with core and
optional work last. A shortened variant is built by dropping droppable work first, then the
lowest-priority accessories, then trimming accessory sets; it never discards "whatever was
last", and it is only reported as validated when the same order rules pass on the result.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from shc.training.mesocycle import SESSION_SET_TARGET

DEFAULT_SESSION_MIN = 75
"""The existing session-time budget (``workout_planner.MAX_SESSION_MIN``)."""
MIN_TRIMMED_SETS = 2
"""An accessory is trimmed down to this many sets before it is dropped outright."""
ROLES = ("benchmark", "compound", "isolation", "accessory", "core", "optional")
_DROPPABLE_ROLES = frozenset({"core", "optional"})


def session_sets(minutes: int | None) -> int:
    """Set capacity of a window: the existing set target scaled by the existing time budget."""
    mins = DEFAULT_SESSION_MIN if minutes is None else min(minutes, DEFAULT_SESSION_MIN)
    return min(SESSION_SET_TARGET, mins * SESSION_SET_TARGET // DEFAULT_SESSION_MIN)


@dataclass(frozen=True)
class Movement:
    """One candidate movement; ``credits`` are every muscle it loads (primary included)."""

    name: str
    primary: str
    role: str
    sets: int
    credits: frozenset[str] = field(default_factory=frozenset)
    time_sensitive: bool = False
    protected: bool = False

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise ValueError(f"unknown role {self.role!r}")

    @property
    def droppable(self) -> bool:
        return self.role in _DROPPABLE_ROLES and not self.protected


def _impairs_later(m: Movement, later: list[Movement]) -> bool:
    """True when ``m`` would pre-fatigue a protected movement that follows it."""
    return any(x.protected and (m.credits & x.credits or m.primary in x.credits) for x in later)


def order_session(
    items: list[Movement],
    benchmark: str | None = None,
    priority_muscles: frozenset[str] = frozenset(),
) -> list[Movement]:
    """Rank movements; ties break on name so the same inputs always give the same order."""

    def tier(m: Movement) -> int:
        if m.name == benchmark:
            return 0
        if m.time_sensitive:
            return 1
        if m.role in ("compound", "benchmark"):
            return 2
        if m.role in _DROPPABLE_ROLES:
            return 5
        return 3 if m.primary in priority_muscles else 4

    ranked = sorted(items, key=lambda m: (tier(m), m.name))
    # A priority isolation only keeps its early slot if it cannot impair a later protected lift.
    out: list[Movement] = []
    for i, m in enumerate(ranked):
        if tier(m) == 3 and _impairs_later(m, ranked[i + 1 :]):
            continue
        out.append(m)
    held = [m for m in ranked if m not in out]
    pos = max((i for i, m in enumerate(out) if tier(m) <= 2), default=-1) + 1
    return [*out[:pos], *held, *out[pos:]]


def validate_order(
    items: list[Movement], benchmark: str | None = None, capacity_sets: int | None = None
) -> list[str]:
    """Violations of the order rules; an empty list means the session is valid."""
    problems: list[str] = []
    if benchmark and benchmark in {m.name for m in items} and items[0].name != benchmark:
        problems.append(f"{benchmark} is the held benchmark and must open the session")
    for i, m in enumerate(items):
        if m.role in ("isolation", "accessory") and _impairs_later(m, items[i + 1 :]):
            problems.append(f"{m.name} would pre-fatigue a later protected movement")
    first_droppable = next((i for i, m in enumerate(items) if m.droppable), None)
    if first_droppable is not None and any(
        x.protected and not x.droppable for x in items[first_droppable:]
    ):
        problems.append("droppable work sits ahead of protected work")
    if capacity_sets is not None and sum(m.sets for m in items) > capacity_sets:
        problems.append(f"{sum(m.sets for m in items)} sets exceed the {capacity_sets}-set window")
    return problems


def shorten_session(
    items: list[Movement],
    minutes: int | None,
    benchmark: str | None = None,
    priority_muscles: frozenset[str] = frozenset(),
    assigned: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Fit ``items`` into ``minutes``, protecting the benchmark and any active assignment.

    Args:
        items: The full session's movements.
        minutes: Window; ``None`` keeps the default budget.
        benchmark: Held benchmark lift, never dropped or trimmed below its prescription.
        priority_muscles: Muscles whose isolations rank ahead of other accessories.
        assigned: Movements an active trial requires; treated as protected.

    Returns:
        ``{"items", "dropped", "trimmed", "capacity", "validated", "violations", "status"}``.
        ``status`` is ``"feasible"`` or ``"infeasible"``; an infeasible window returns the
        protected core unchanged and says so, never an invented workout.
    """
    cap = session_sets(minutes)
    keep = {m.name: m for m in items}
    fixed = {n for n, m in keep.items() if m.protected or n == benchmark or n in assigned}
    work = list(order_session(list(keep.values()), benchmark, priority_muscles))
    dropped: list[dict[str, str]] = []
    trimmed: list[dict[str, Any]] = []

    def total() -> int:
        return sum(m.sets for m in work)

    # 1) droppable work, last in order first.
    for m in [m for m in reversed(work) if m.droppable and m.name not in fixed]:
        if total() <= cap:
            break
        work.remove(m)
        dropped.append({"name": m.name, "reason": "droppable work cut for the shorter window"})
    # 2) trim then drop the lowest-priority accessories, from the back of the ranked order.
    for m in [m for m in reversed(work) if m.name not in fixed and m.role != "compound"]:
        while total() > cap and m.sets > MIN_TRIMMED_SETS:
            idx = work.index(m)
            work[idx] = replace(m, sets=m.sets - 1)
            m = work[idx]
            if not trimmed or trimmed[-1]["name"] != m.name:
                trimmed.append({"name": m.name, "to_sets": m.sets})
            else:
                trimmed[-1]["to_sets"] = m.sets
    for m in [m for m in reversed(work) if m.name not in fixed and m.role != "compound"]:
        if total() <= cap:
            break
        work.remove(m)
        dropped.append({"name": m.name, "reason": "lowest-priority accessory cut for the window"})
    # 3) other compounds last, after every accessory has gone.
    for m in [m for m in reversed(work) if m.name not in fixed]:
        if total() <= cap:
            break
        work.remove(m)
        dropped.append({"name": m.name, "reason": "compound cut: nothing lower-priority remained"})
    violations = validate_order(work, benchmark, cap)
    return {
        "items": [m.name for m in work],
        "sets": {m.name: m.sets for m in work},
        "dropped": dropped,
        "trimmed": trimmed,
        "capacity": cap,
        "validated": not violations,
        "violations": violations,
        "status": "feasible" if total() <= cap else "infeasible",
    }
