"""STRIDE milestone 5, acceptance 25 and 30: Plan my day."""

from __future__ import annotations

from datetime import datetime, timedelta

from shc.stride import planning
from shc.stride.fixture import TZ, demo_now, demo_records, t
from shc.stride.models import Meeting
from shc.stride.planning import FreeBlock, Task


def _blocks(work_end=None, meetings=None):
    work_end = work_end or t(10, 30)
    records = demo_records()
    ms = meetings if meetings is not None else list(records.meetings.values())
    return planning.free_blocks(ms, demo_now(), work_start=t(9), work_end=work_end)


def _plan(tasks, blocks=None, **kw):
    return planning.plan_day(tasks, blocks or _blocks(), TZ, **kw)


def test_stride_25_free_blocks_are_18_plus_45() -> None:
    blocks = _blocks()
    assert [b.minutes for b in blocks] == [18, 45]
    plan = _plan([])
    assert (plan.free_minutes, plan.largest_block) == (63, 45)


def test_stride_25_overlapping_meeting_is_not_subtracted_twice() -> None:
    extra = Meeting(event_id="X", occurrence_id="X", start=t(9, 40), end=t(10, 0))
    ms = [*demo_records().meetings.values(), extra]
    assert [b.minutes for b in _blocks(meetings=ms)] == [18, 30]


def test_stride_25_fifty_uninterrupted_minutes_cannot_fit_and_offers_split() -> None:
    task = Task(id="T", title="Deep work", estimate_minutes=50, deadline=t(16))
    plan = _plan([task])
    c = plan.conflicts[0]
    assert c.kind == "no_block_fits" and plan.moves == ()
    assert c.split_options and sum(c.split_options[0]) == 50
    assert c.draft and "original deadline stands" in c.draft
    assert plan.excess_effort == 0


def test_stride_25_unknown_effort_never_says_everything_fits() -> None:
    ok = _plan([Task(id="A", title="A", estimate_minutes=20)])
    assert ok.summary.startswith("Everything") and not ok.conflicts
    plan = _plan([Task(id="A", title="A", estimate_minutes=20), Task(id="U", title="Unknown")])
    assert "Everything" not in plan.summary
    assert plan.unestimated == ("U",) and plan.known_effort == 20
    assert [c.kind for c in plan.conflicts] == ["unknown_effort"]


def test_stride_25_stale_calendar_suppresses_free_time_advice() -> None:
    plan = _plan([Task(id="A", title="A", estimate_minutes=20)], calendar_status="stale")
    assert plan.status == "calendar_stale" and plan.free_minutes is None and plan.moves == ()


def test_stride_25_deadline_after_block_is_a_conflict_not_a_move_of_the_deadline() -> None:
    task = Task(id="D", title="Due early", estimate_minutes=45, deadline=t(9, 20))
    plan = _plan([task])
    assert "after_deadline" in [c.kind for c in plan.conflicts]
    assert task.deadline == t(9, 20)


def test_stride_25_apply_selected_only_then_undo_preserves_concurrent_edits() -> None:
    tasks = {
        "A": Task(id="A", title="A", estimate_minutes=18, deadline=t(16)),
        "B": Task(id="B", title="B", estimate_minutes=40, deadline=t(17)),
    }
    plan = _plan(list(tasks.values()))
    assert len(plan.moves) == 2 and not any(m.approved for m in plan.moves)
    new, batch = planning.apply_moves(tasks, plan, [plan.moves[0].id], "batch-0001")
    changed = [k for k in new if new[k].planned]
    assert changed == [plan.moves[0].task_id]
    other = plan.moves[0].task_id
    edited = {**new, other: new[other].model_copy(update={"title": "Renamed", "deadline": t(15)})}
    undone, conflicts = planning.undo_batch(edited, batch)
    assert conflicts == [] and undone[other].planned == ()
    assert undone[other].title == "Renamed" and undone[other].deadline == t(15)
    replanned = {
        **new,
        other: new[other].model_copy(
            update={"planned": (planning.Slot(start=t(9, 45), end=t(10, 0)),)}
        ),
    }
    _, conflicts = planning.undo_batch(replanned, batch)
    assert len(conflicts) == 1


def test_stride_25_stale_preview_is_a_conflict_not_forced() -> None:
    tasks = {"A": Task(id="A", title="A", estimate_minutes=18)}
    plan = _plan(list(tasks.values()))
    tasks["A"] = tasks["A"].model_copy(update={"revision": 2})
    new, batch = planning.apply_moves(tasks, plan, [plan.moves[0].id], "batch-0002")
    assert batch.entries == () and batch.conflicts and new["A"].planned == ()


def test_stride_30_shortfall_of_75_for_255_in_180_with_approval_and_deadlines_kept() -> None:
    start = datetime(2026, 12, 15, 9, 0, tzinfo=TZ)
    blocks = [
        FreeBlock(
            start=start + timedelta(hours=i * 2),
            end=start + timedelta(hours=i * 2, minutes=60),
            minutes=60,
        )
        for i in range(3)
    ]
    tasks = {
        f"W{i}": Task(
            id=f"W{i}",
            title=f"Work {i}",
            estimate_minutes=85,
            deadline=t(17),
            uninterrupted=False,
            rank=i,
        )
        for i in range(3)
    }
    plan = _plan(list(tasks.values()), blocks)
    assert (plan.known_effort, plan.free_minutes, plan.excess_effort) == (255, 180, 75)
    assert "Shortfall 75" in plan.summary and plan.requires_approval
    assert sum(m.minutes for m in plan.moves) == 180 and not any(m.approved for m in plan.moves)
    assert not plan.external_writes
    new, _ = planning.apply_moves(tasks, plan, [plan.moves[0].id], "batch-0030")
    assert all(new[k].deadline == tasks[k].deadline for k in tasks)
    assert sum(1 for k in new if new[k].planned) == 1
