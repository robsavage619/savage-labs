"""Plan my day: free blocks, estimated work, previewed moves and batch undo.

Pure functions over explicit inputs. Free time is working hours minus the union of busy
intervals and breaks, clipped to the remaining day. Nothing here edits an Outlook event,
contacts a provider or moves a deadline: a move only proposes a planned time slot, it
needs approval, and undo restores that slot without touching other edits.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from .agenda import is_busy
from .models import Meeting
from .timeutil import as_utc, clock_label, merge_busy, minutes_floor

WORK_START = time(9, 0)
WORK_END = time(17, 30)
SPLIT_MIN = 15  # smallest piece an editable split offers


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Slot(_M):
    start: datetime
    end: datetime


class Task(_M):
    """Confirmed work. ``estimate_minutes`` None means effort is unknown, never zero."""

    id: str
    title: str
    estimate_minutes: int | None = Field(default=None, ge=1, le=1440)
    deadline: datetime | None = None
    rank: int = 100
    uninterrupted: bool = True
    planned: tuple[Slot, ...] = ()
    revision: int = 1


class FreeBlock(_M):
    start: datetime
    end: datetime
    minutes: int


class Move(_M):
    id: str
    task_id: str
    start: datetime
    end: datetime
    minutes: int
    reason: str
    base_revision: int
    approved: bool = False


class Conflict(_M):
    task_id: str
    kind: Literal["no_block_fits", "after_deadline", "short_of_time", "unknown_effort"]
    text: str
    split_options: tuple[tuple[int, ...], ...] = ()
    draft: str | None = None


class Plan(_M):
    status: Literal["ok", "calendar_stale"]
    free_minutes: int | None
    largest_block: int | None
    known_effort: int
    excess_effort: int | None
    blocks: tuple[FreeBlock, ...]
    moves: tuple[Move, ...]
    conflicts: tuple[Conflict, ...]
    unestimated: tuple[str, ...]
    summary: str
    requires_approval: bool = True
    external_writes: bool = False


def free_blocks(
    meetings: list[Meeting],
    now: datetime,
    *,
    work_start: datetime,
    work_end: datetime,
    breaks: list[tuple[datetime, datetime]] | None = None,
) -> list[FreeBlock]:
    """Working hours minus merged busy time and breaks, clipped to ``now`` onward."""
    lo, hi = max(as_utc(work_start), as_utc(now)), as_utc(work_end)
    busy = [(m.start, m.end, m.occurrence_id) for m in meetings if is_busy(m)]
    busy += [(s, e, f"break{i}") for i, (s, e) in enumerate(breaks or [])]
    out: list[FreeBlock] = []
    cursor = lo
    for b in merge_busy(busy):
        if b.end <= cursor:
            continue
        if b.start >= hi:
            break
        if b.start > cursor:
            out.append(_block(cursor, min(b.start, hi)))
        cursor = max(cursor, b.end)
    if cursor < hi:
        out.append(_block(cursor, hi))
    return [b for b in out if b.minutes > 0]


def _block(start: datetime, end: datetime) -> FreeBlock:
    return FreeBlock(start=start, end=end, minutes=minutes_floor(end - start))


def day_window(day_now: datetime, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Configured working hours on the local date of ``day_now``."""
    d = as_utc(day_now).astimezone(tz).date()
    return (
        datetime.combine(d, WORK_START, tzinfo=tz),
        datetime.combine(d, WORK_END, tzinfo=tz),
    )


def _order(tasks: list[Task]) -> list[Task]:
    far = datetime.max.replace(tzinfo=UTC)
    return sorted(tasks, key=lambda t: (t.deadline or far, t.rank, t.id))


def _splits(estimate: int, blocks: list[int]) -> tuple[tuple[int, ...], ...]:
    """One editable split across the open blocks, largest block first."""
    pieces: list[int] = []
    left = estimate
    for size in sorted(blocks, reverse=True):
        take = min(size, left)
        if take >= SPLIT_MIN or take == left:
            pieces.append(take)
            left -= take
        if left == 0:
            return (tuple(pieces),)
    return ()


def plan_day(
    tasks: list[Task],
    blocks: list[FreeBlock],
    tz: ZoneInfo,
    *,
    calendar_status: str = "fresh",
    help_to: str = "the requester",
) -> Plan:
    """Propose slots for estimated tasks, by deadline then rank, keeping uninterrupted tasks whole.

    Args:
        tasks: Confirmed tasks; unknown estimates are listed apart and never counted as zero.
        blocks: Free blocks from ``free_blocks``.
        tz: Display zone for text.
        calendar_status: Anything but ``fresh`` withholds free-time advice.
        help_to: Who a local renegotiation draft is addressed to.

    Returns:
        A plan whose moves are all unapproved previews. No deadline is changed.
    """
    estimated = [t for t in tasks if t.estimate_minutes is not None]
    unknown = tuple(sorted(t.id for t in tasks if t.estimate_minutes is None))
    known = sum(t.estimate_minutes or 0 for t in estimated)
    if calendar_status != "fresh":
        return Plan(
            status="calendar_stale",
            free_minutes=None,
            largest_block=None,
            known_effort=known,
            excess_effort=None,
            blocks=(),
            moves=(),
            conflicts=(),
            unestimated=unknown,
            summary="Calendar data is stale: free time is not shown and nothing is proposed.",
        )
    free = sum(b.minutes for b in blocks)
    largest = max((b.minutes for b in blocks), default=0)
    left = {i: b.minutes for i, b in enumerate(blocks)}
    cursor = {i: b.start for i, b in enumerate(blocks)}
    moves: list[Move] = []
    conflicts: list[Conflict] = []

    def put(task: Task, i: int, minutes: int, n: int) -> Move:
        start = cursor[i]
        end = start + timedelta(minutes=minutes)
        cursor[i], left[i] = end, left[i] - minutes
        why = f"{minutes} min of {task.estimate_minutes} in the open block at {clock_label(start, tz)}"
        if task.deadline:
            why += f"; due {clock_label(task.deadline, tz)}"
        return Move(
            id=f"{task.id}:{n}",
            task_id=task.id,
            start=start,
            end=end,
            minutes=minutes,
            reason=why,
            base_revision=task.revision,
        )

    for task in _order(estimated):
        need = task.estimate_minutes or 0
        if task.uninterrupted:
            fit = next((i for i in sorted(left) if left[i] >= need), None)
            if fit is None:
                conflicts.append(
                    Conflict(
                        task_id=task.id,
                        kind="no_block_fits",
                        text=f"{task.title}: {need} uninterrupted minutes do not fit; "
                        f"the largest open block is {max(left.values(), default=0)} min.",
                        split_options=_splits(need, list(left.values())),
                        draft=f"Hi {help_to}, I cannot fit {task.title} ({need} min) in one block "
                        "today. Can we split it or move the date? The original deadline stands "
                        "until we agree.",
                    )
                )
                continue
            moves.append(put(task, fit, need, 0))
            placed = [moves[-1]]
        else:
            placed, remaining = [], need
            for i in sorted(left):
                take = min(left[i], remaining)
                if take > 0:
                    placed.append(put(task, i, take, len(placed)))
                    remaining -= take
                if remaining == 0:
                    break
            moves.extend(placed)
            if remaining:
                conflicts.append(
                    Conflict(
                        task_id=task.id,
                        kind="short_of_time",
                        text=f"{task.title}: {remaining} min do not fit in today's open time.",
                        draft=f"Hi {help_to}, {task.title} is short by {remaining} min today. "
                        "Can we renegotiate scope or date? The original deadline stands.",
                    )
                )
        if task.deadline and placed and max(m.end for m in placed) > task.deadline:
            conflicts.append(
                Conflict(
                    task_id=task.id,
                    kind="after_deadline",
                    text=f"{task.title} would finish after its deadline "
                    f"({clock_label(task.deadline, tz)}). The deadline is unchanged.",
                    draft=f"Hi {help_to}, {task.title} fits only after its "
                    f"{clock_label(task.deadline, tz)} deadline. Can you help or renegotiate?",
                )
            )
    for tid in unknown:
        title = next(t.title for t in tasks if t.id == tid)
        conflicts.append(
            Conflict(task_id=tid, kind="unknown_effort", text=f"{title}: effort is unknown.")
        )
    excess = max(0, known - free)
    if unknown:
        summary = (
            f"{len(unknown)} task(s) have no estimate, so the day cannot be called fully planned."
        )
    elif conflicts or excess:
        summary = f"Not everything fits: {len(conflicts)} conflict(s)."
    else:
        summary = "Everything with a known estimate fits in the open blocks."
    if excess:
        summary += f" Shortfall {excess} min ({known} planned work in {free} free)."
    return Plan(
        status="ok",
        free_minutes=free,
        largest_block=largest,
        known_effort=known,
        excess_effort=excess,
        blocks=tuple(blocks),
        moves=tuple(moves),
        conflicts=tuple(conflicts),
        unestimated=unknown,
        summary=summary,
    )


class BatchEntry(_M):
    task_id: str
    before: tuple[Slot, ...]
    after: tuple[Slot, ...]


class Batch(_M):
    id: str
    entries: tuple[BatchEntry, ...]
    conflicts: tuple[str, ...] = ()


def apply_moves(
    tasks: dict[str, Task], plan: Plan, selected: list[str], batch_id: str
) -> tuple[dict[str, Task], Batch]:
    """Apply only the selected moves. A task edited since the preview is reported, not changed.

    Raises:
        ValueError: If a selected move ID is not in the plan.
    """
    by_id = {m.id: m for m in plan.moves}
    unknown = [s for s in selected if s not in by_id]
    if unknown:
        raise ValueError(f"unknown move ids: {unknown}")
    grouped: dict[str, list[Move]] = {}
    for mid in selected:
        grouped.setdefault(by_id[mid].task_id, []).append(by_id[mid])
    out = dict(tasks)
    entries: list[BatchEntry] = []
    conflicts: list[str] = []
    for tid in sorted(grouped):
        cur = out.get(tid)
        if cur is None or cur.revision != grouped[tid][0].base_revision:
            conflicts.append(f"{tid}: changed since the preview; nothing applied")
            continue
        slots = tuple(Slot(start=m.start, end=m.end) for m in grouped[tid])
        out[tid] = cur.model_copy(update={"planned": slots, "revision": cur.revision + 1})
        entries.append(BatchEntry(task_id=tid, before=cur.planned, after=slots))
    return out, Batch(id=batch_id, entries=tuple(entries), conflicts=tuple(conflicts))


def undo_batch(tasks: dict[str, Task], batch: Batch) -> tuple[dict[str, Task], list[str]]:
    """Restore each task's previous slots when the plan is still the one the batch wrote.

    Other edits (title, deadline, estimate) made since are preserved. If the slots were
    changed by someone else, that task is left alone and reported.
    """
    out = dict(tasks)
    conflicts: list[str] = []
    for e in batch.entries:
        cur = out.get(e.task_id)
        if cur is None:
            conflicts.append(f"{e.task_id}: no longer exists")
        elif cur.planned != e.after:
            conflicts.append(f"{e.task_id}: plan changed since apply; left as is")
        else:
            out[e.task_id] = cur.model_copy(
                update={"planned": e.before, "revision": cur.revision + 1}
            )
    return out, conflicts
