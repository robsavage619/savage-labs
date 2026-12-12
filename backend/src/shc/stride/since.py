"""Since-you-last-checked: diff the acknowledged checkpoint against the current snapshot.

Baselines are per source scope. A different scope fingerprint starts a new baseline instead
of reading access changes as new work. Acknowledging advances only the displayed facts.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from .models import (
    LocalOverrides,
    Records,
    ReviewCheckpoint,
    SinceChange,
    SinceState,
    WaitingItem,
)
from .sources import health_status, source_name
from .timeutil import clock_label

FACT_SOURCES = ("jira", "github")
STATUS_TEXT = {
    "todo": "To do",
    "in_progress": "In progress",
    "review": "In review",
    "blocked": "Blocked",
    "done": "Done",
    "unknown": "an unmapped status",
}


def current_facts(records: Records) -> dict[str, dict[str, str]]:
    """Per-source ``entity -> state`` digest of the current snapshot."""
    jira = {i.key: i.status for i in records.issues.values()}
    github = {}
    for p in records.pull_requests.values():
        if p.state != "open":
            github[p.ref] = p.state
        else:
            github[p.ref] = "reviewed" if p.first_human_review_at else "unreviewed"
    return {"jira": jira, "github": github}


def _join(items: list[str]) -> str:
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + f" and {items[-1]}"


def _describe(source: str, old: str | None, new: str) -> tuple[str, str]:
    """Map a state change to (heading, phrase)."""
    if source == "jira":
        if new == "blocked":
            return "need_decision", "became Blocked"
        if new == "done":
            return "moved_forward", "done"
        if old == "blocked":
            return "moved_forward", "left Blocked"
        if old is None:
            return "moved_forward", "added to the sprint"
        return "moved_forward", f"moved to {STATUS_TEXT.get(new, new)}"
    if new == "unreviewed":
        return "need_decision", "needs a first review"
    if new == "reviewed":
        return "moved_forward", "got a first review"
    return "moved_forward", f"is now {new}"


def _label(records: Records, source: str, key: str) -> str:
    if source == "github" and (
        pr := next((p for p in records.pull_requests.values() if p.ref == key), None)
    ):
        return f"#{pr.number}"
    return key


def initial_checkpoints(records: Records, now: datetime) -> list[ReviewCheckpoint]:
    """Baseline every complete fact source at its current snapshot."""
    facts = current_facts(records)
    out = []
    for h in sorted(records.source_health.values(), key=lambda x: x.key):
        if (
            h.source in FACT_SOURCES
            and h.last_complete_success
            and not h.partial
            and not h.error_class
        ):
            out.append(
                ReviewCheckpoint(
                    account=h.account,
                    source=h.source,
                    scope_fingerprint=h.scope_fingerprint,
                    acknowledged_revision=h.snapshot_revision,
                    timestamp=now,
                    observed=dict(facts[h.source]),
                )
            )
    return out


def derive_since(
    records: Records,
    local: LocalOverrides,
    now: datetime,
    tz: ZoneInfo,
    open_promises: list[tuple[str, str]],
) -> SinceState:
    """Build the change list.

    Args:
        records: Current snapshot.
        local: Overrides holding checkpoints and the resume note.
        now: Current instant.
        tz: Display zone.
        open_promises: ``(action_id, text)`` of confirmed open promises, for "still waiting".
    """
    facts = current_facts(records)
    threshold = timedelta(hours=records.config.pr_wait_threshold_hours)
    ck = {(c.source, c.account): c for c in local.checkpoints}
    changes: list[tuple[str, str, str, str | None, str, datetime]] = []
    waiting: list[WaitingItem] = []
    warnings: list[str] = []
    rebase: list[str] = []
    displayed: dict[str, dict[str, str]] = {}
    revisions: dict[str, str] = {}
    diffed = missing = scoped = 0
    first_seen: list[datetime] = []

    for h in sorted(records.source_health.values(), key=lambda x: x.key):
        if h.source not in FACT_SOURCES:
            continue
        name = source_name(h.source)
        if h.last_complete_success:
            first_seen.append(h.last_complete_success)
        c = ck.get((h.source, h.account))
        if health_status(h, now) != "fresh":
            warnings.append(
                f"{name} is incomplete; its changes are held at the last acknowledged read"
            )
            continue
        if c is None:
            missing += 1
            continue
        if c.scope_fingerprint != h.scope_fingerprint:
            scoped += 1
            rebase.append(h.key)
            warnings.append(f"{name} scope changed; starting a new baseline")
            continue
        diffed += 1
        now_facts = facts[h.source]
        displayed[h.key] = {}
        if h.snapshot_revision:
            revisions[h.key] = h.snapshot_revision
        for key, new in sorted(now_facts.items()):
            old = c.observed.get(key)
            ent = f"{h.source}:{key}"
            if old != new:
                displayed[h.key][key] = new
                heading, phrase = _describe(h.source, old, new)
                cause = (
                    records.issues[key].change_cause
                    if h.source == "jira" and key in records.issues
                    else None
                )
                when = (
                    (
                        records.issues[key].updated_at
                        if h.source == "jira" and key in records.issues
                        else None
                    )
                    or h.last_complete_success
                    or now
                )
                changes.append((heading, phrase, ent, cause, _label(records, h.source, key), when))
                continue
            if h.source == "jira" and new == "blocked":
                waiting.append(WaitingItem(entity_id=ent, text=f"{key} still blocked"))
            elif h.source == "github" and new == "unreviewed":
                pr = next(p for p in records.pull_requests.values() if p.ref == key)
                if (
                    pr.ready_at
                    and pr.history_complete
                    and (c.timestamp - pr.ready_at) < threshold <= (now - pr.ready_at)
                ):
                    changes.append(
                        (
                            "need_decision",
                            f"has now waited {records.config.pr_wait_threshold_hours}h "
                            "for a first review",
                            ent,
                            None,
                            f"#{pr.number}",
                            now,
                        )
                    )
                else:
                    waiting.append(
                        WaitingItem(
                            entity_id=ent, text=f"#{pr.number} still waiting for a first review"
                        )
                    )

    groups: dict[tuple[str, str, str], dict] = {}
    for heading, phrase, ent, cause, label, when in changes:
        gk = (heading, phrase, f"cause:{cause}" if cause else ent)
        g = groups.setdefault(gk, {"ents": [], "labels": [], "when": when})
        g["ents"].append(ent)
        g["labels"].append(label)
        g["when"] = max(g["when"], when)
    outcomes = sorted(
        groups.items(), key=lambda kv: (-len(kv[1]["ents"]), -kv[1]["when"].timestamp(), kv[0][1])
    )
    need = [
        SinceChange(
            heading="need_decision", text=f"{_join(g['labels'])} {gk[1]}", entity_ids=g["ents"]
        )
        for gk, g in outcomes
        if gk[0] == "need_decision"
    ]
    moved = [
        SinceChange(
            heading="moved_forward", text=f"{_join(g['labels'])} {gk[1]}", entity_ids=g["ents"]
        )
        for gk, g in outcomes
        if gk[0] == "moved_forward"
    ]
    count = len(need) + len(moved)
    waiting += [WaitingItem(entity_id=f"promise:{pid}", text=text) for pid, text in open_promises]

    if diffed:
        state, label = (
            "valid",
            f"Since you last checked · {count} change{'s' if count != 1 else ''}",
        )
    elif scoped:
        state, label = "scope_changed", "New baseline after a scope change"
    elif missing and first_seen:
        state, label = "first_run", f"Tracking from {clock_label(min(first_seen), tz)}"
    elif warnings:
        state, label = "incomplete", "Comparison held until sources complete"
    else:
        state, label = "none", ""
    show = state == "valid"
    return SinceState(
        state=state,  # type: ignore[arg-type]
        label=label,
        count=count if show else 0,
        resume_note=local.view.resume_note,
        preview=(need + moved)[:3] if show else [],
        need_decision=need if show else [],
        moved_forward=moved if show else [],
        still_waiting=waiting if show else [],
        coverage_warnings=warnings,
        displayed_facts=displayed if show else {},
        displayed_revisions=revisions if show else {},
        needs_rebaseline=rebase,
    )


def acknowledge(local: LocalOverrides, since: SinceState, now: datetime) -> list[ReviewCheckpoint]:
    """Advance checkpoints for the displayed facts and revisions only.

    A change that arrived after ``since`` was derived is not in ``displayed_facts``, so it
    stays unread. Sources absent from ``since`` keep their checkpoint untouched.
    """
    out = []
    for c in local.checkpoints:
        key = f"{c.source}:{c.account}"
        shown = since.displayed_facts.get(key)
        if shown is None:
            out.append(c)
            continue
        out.append(
            c.model_copy(
                update={
                    "observed": {**c.observed, **shown},
                    "acknowledged_revision": since.displayed_revisions.get(
                        key, c.acknowledged_revision
                    ),
                    "timestamp": now,
                }
            )
        )
    return out
