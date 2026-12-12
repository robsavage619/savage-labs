"""The nine guided routines: deterministic previews over the same derived state.

One handler (``run_routine``) serves the command palette and every contextual button, so
both always show the same scope and result. Output is a labeled sample, needs no model,
sends nothing and edits no calendar. A routine with missing inputs names the gap and never
invents a commitment, attendee, approval or historical change.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .derive import derive_today
from .drafts import AUDIENCES, build_draft
from .models import LocalOverrides, Records, TodayState

ROUTINES: dict[str, dict[str, str]] = {
    "morning": {"command": "/morning", "label": "Start day", "entry": "Today"},
    "catchup": {"command": "/catchup", "label": "Since you last checked", "entry": "Today"},
    "unblock": {"command": "/unblock", "label": "Needs me", "entry": "Delivery"},
    "promises": {"command": "/promises", "label": "Review promises", "entry": "Promises"},
    "standup": {"command": "/standup", "label": "Standup", "entry": "Meetings"},
    "prep": {"command": "/prep", "label": "Prepare for a person", "entry": "Meetings"},
    "shutdown": {"command": "/shutdown", "label": "Close the day", "entry": "Today"},
    "weekly": {"command": "/weekly", "label": "Weekly update", "entry": "Ask Stride"},
    "retro": {"command": "/retro", "label": "Retrospective", "entry": "Delivery"},
}
SAMPLE_LABEL = "Sample data · fictional · not live"
COACHING_QUESTION = "What is one thing that would make the next two weeks easier for you?"
# Fictional directory entries beyond the fixture's own people; two share a first name.
EXTRA_PEOPLE = (
    {"id": "alex-rivera", "name": "Alex Rivera", "team": "Platform"},
    {"id": "alex-kim", "name": "Alex Kim", "team": "Payments"},
)


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Item(_M):
    text: str
    ref: str | None = None


class Section(_M):
    title: str
    items: list[Item] = Field(default_factory=list)


class Candidate(_M):
    id: str
    name: str
    detail: str


class RoutinePreview(_M):
    routine: str
    command: str
    label: str
    entry: str
    sample: bool = True
    sample_label: str = SAMPLE_LABEL
    status: Literal["ok", "needs_selection", "no_history"]
    sections: list[Section] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    offers: list[str] = Field(default_factory=list)
    audience: str | None = None
    acknowledges: bool = False
    sends: bool = False
    changes_calendar: bool = False


def directory(records: Records) -> list[Candidate]:
    """People the sample knows: fixture recipients and owners plus the extra entries."""
    names = {p.recipient for p in records.promises.values() if p.recipient}
    names |= {i.owner for i in records.issues.values() if i.owner}
    people = [Candidate(id=n.lower(), name=n, detail="Checkout team") for n in sorted(names)]
    people += [Candidate(id=p["id"], name=p["name"], detail=p["team"]) for p in EXTRA_PEOPLE]
    return people


def _deadline(row_deadline_label: str | None) -> str:
    return row_deadline_label or "no deadline"


def _gaps(state: TodayState) -> list[str]:
    return [f"{r.source}: {r.warning}" for r in state.sources.rows if r.warning]


def run_routine(
    routine_id: str,
    records: Records,
    local: LocalOverrides,
    now: datetime,
    *,
    person_id: str | None = None,
    query: str | None = None,
    audience: str | None = None,
    baseline: object | None = None,
) -> RoutinePreview:
    """Preview one routine.

    Args:
        routine_id: One of ``ROUTINES``.
        records: Normalized facts.
        local: Local overrides.
        now: Explicit clock.
        person_id: Chosen identity for ``prep``.
        query: Name typed after ``/prep``.
        audience: Audience for ``weekly``.
        baseline: A prior snapshot; none exists offline, so history is never claimed.

    Raises:
        ValueError: Unknown routine, audience or person.
    """
    meta = ROUTINES.get(routine_id)
    if meta is None:
        raise ValueError(f"unknown routine {routine_id!r}")
    state = derive_today(records, local, now)
    base = {"routine": routine_id, **meta}
    gaps = _gaps(state)

    def done(status: str = "ok", **kw) -> RoutinePreview:
        return RoutinePreview(status=status, gaps=kw.pop("gaps", gaps), **base, **kw)  # type: ignore[arg-type]

    if routine_id == "morning":
        promises = [
            Item(
                text=f"{p.title} ({p.recipient or 'no recipient'}), {_deadline(p.deadline.label)}",
                ref=p.action_id,
            )
            for p in state.promises.confirmed
        ]
        pick = state.primary
        return done(
            sections=[
                Section(title="Next hard stop", items=[Item(text=state.agenda.headline)]),
                Section(title="Outstanding promises", items=promises),
                Section(
                    title="One intervention",
                    items=[Item(text=f"{pick.kicker}: {pick.title}", ref=pick.id)] if pick else [],
                ),
            ],
            offers=["plan_my_day"],
        )
    if routine_id == "catchup":
        s = state.since
        return done(
            sections=[
                Section(
                    title="Resume note", items=[Item(text=s.resume_note)] if s.resume_note else []
                ),
                Section(title=s.label, items=[Item(text=c.text) for c in s.preview]),
            ],
            offers=["mark_reviewed"],
        )
    if routine_id == "unblock":
        rows = [
            a
            for a in [state.primary, *state.secondary, *state.more]
            if a and a.kind in ("decision", "pr_review")
        ]
        return done(
            sections=[
                Section(
                    title="Needs you",
                    items=[
                        Item(
                            text=f"{a.kicker}: {a.title}. Evidence: {len(a.why.claims)} source item(s)",
                            ref=a.id,
                        )
                        for a in rows
                    ],
                )
            ]
        )
    if routine_id == "promises":
        confirmed = state.promises.confirmed
        return done(
            sections=[
                Section(
                    title="Due",
                    items=[
                        Item(
                            text=f"{p.title}: deadline {_deadline(p.deadline.label)}",
                            ref=p.action_id,
                        )
                        for p in confirmed
                        if p.deadline.kind != "none"
                    ],
                ),
                Section(
                    title="Waiting",
                    items=[
                        Item(text=f"{d.title}, wakes {d.wake_label}", ref=d.action_id)
                        for d in state.deferred
                    ],
                ),
                Section(
                    title="Unconfirmed",
                    items=[
                        Item(
                            text=f"{s.title}: {s.ambiguity or 'unconfirmed'} (follow-up date, not a deadline)",
                            ref=s.action_id,
                        )
                        for s in state.promises.suggestions
                    ],
                ),
            ]
        )
    if routine_id == "standup":
        d = build_draft(records, state, "standup", [])
        return done(
            sections=[Section(title="Standup preview", items=[Item(text=x) for x in d.lines])],
            audience="standup",
        )
    if routine_id == "prep":
        people = directory(records)
        q = (query or "").strip().lower()
        if person_id is None:
            hits = [p for p in people if q and any(w.startswith(q) for w in p.name.lower().split())]
            if len(hits) != 1:
                return done(
                    "needs_selection",
                    candidates=hits or people,
                    gaps=["Choose who you mean before any personal context loads."],
                )
            person_id = hits[0].id
        person = next((p for p in people if p.id == person_id), None)
        if person is None:
            raise ValueError(f"unknown person {person_id!r}")
        mine = [
            p
            for p in state.promises.confirmed
            if (p.recipient or "").lower() == person.name.lower()
        ]
        return done(
            sections=[
                Section(
                    title=f"Promises to {person.name}",
                    items=[
                        Item(text=f"{p.title}, {_deadline(p.deadline.label)}", ref=p.action_id)
                        for p in mine
                    ],
                ),
                Section(title="Previous decisions", items=[]),
                Section(title="One coaching question", items=[Item(text=COACHING_QUESTION)]),
            ],
            gaps=[*gaps, "No previous decisions are recorded for this person in the sample."],
        )
    if routine_id == "shutdown":
        return done(
            sections=[
                Section(
                    title="Open promises",
                    items=[
                        Item(text=f"{p.title}, due {_deadline(p.deadline.label)}", ref=p.action_id)
                        for p in state.promises.confirmed
                    ],
                ),
                Section(
                    title="Waiting",
                    items=[Item(text=d.title, ref=d.action_id) for d in state.deferred],
                ),
                Section(
                    title="Unanswered requests",
                    items=[
                        Item(text=f"{a.kicker}: {a.title}", ref=a.id)
                        for a in [state.primary, *state.secondary, *state.more]
                        if a
                    ],
                ),
                Section(
                    title="Rule",
                    items=[
                        Item(
                            text="Unresolved items keep their original due times unless you edit them."
                        )
                    ],
                ),
            ]
        )
    # weekly and retro: history needs a baseline, and the offline build has none.
    snapshot = Section(title="Current snapshot", items=[Item(text=x) for x in state.team.strip])
    if baseline is None:
        gaps = [*gaps, "No baseline snapshot: no historical change or trend is claimed."]
        status = "no_history"
    else:
        status = "ok"
    if routine_id == "weekly":
        if audience is not None and audience not in AUDIENCES:
            raise ValueError(f"unknown audience {audience!r}")
        return done(status, sections=[snapshot], audience=audience or "leadership", gaps=gaps)
    return done(
        status,
        sections=[snapshot, Section(title="Repeated delays", items=[])],
        gaps=[*gaps, "Repeated-delay trends are suppressed without history."],
    )
