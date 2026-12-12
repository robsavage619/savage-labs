"""``derive_today``: the one pure function that turns records into page state.

Serves the offline fixture and, later, live data. It never reads the system clock, the
network or a database; ``now`` is an explicit argument.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from .agenda import build_agenda, is_busy
from .models import (
    Action,
    ActionView,
    ClaimView,
    DeadlineOption,
    DeadlineView,
    DeferredRow,
    Evidence,
    FyiGroup,
    FyiState,
    LocalOverrides,
    Promise,
    PromiseRow,
    PromisesState,
    PromiseState,
    Records,
    SuggestionRow,
    SwitchOffer,
    TodayState,
    WhyThis,
)
from .pr import PrVerdict, evaluate_pr
from .since import derive_since
from .sources import build_sources, source_name
from .store import content_revision
from .team import build_team
from .timeutil import (
    as_utc,
    clock_label,
    date_label,
    local_date,
    local_midnight,
    minutes_ceil,
    minutes_floor,
)

PROMISE_SHOWN_LIMIT = 3
SECONDARY_SHOWN = 2
SOON = timedelta(minutes=60)
PREP_WINDOW = timedelta(minutes=30)
REQUEST_KINDS = ("decision", "request", "pr_review", "follow_up")
KICKER = {
    "decision": "Decide",
    "request": "Reply",
    "pr_review": "Review",
    "follow_up": "Follow up",
    "promise": "Your promise",
    "capture": "Captured",
}


@dataclass(frozen=True)
class _Dl:
    instant: datetime | None
    on: date | None
    options: tuple[DeadlineOption, ...]


@dataclass
class _Eff:
    action: Action
    title: str
    dl: _Dl
    state: Literal["active", "deferred", "closed"]
    wake: datetime | None
    waiting_on: str | None
    woken: bool
    promise: Promise | None
    p_state: PromiseState | None
    completed: datetime | None
    authorized: bool
    verdict: PrVerdict | None
    band: int | None = None
    reason: str = ""


def _due_ts(dl: _Dl, tz: ZoneInfo) -> float | None:
    """Sort instant. Date-only uses the moment it becomes overdue; no hour is ever shown."""
    if dl.instant is not None:
        return dl.instant.timestamp()
    if dl.on is not None:
        return local_midnight(dl.on + timedelta(days=1), tz).timestamp()
    return None


def _resolve_deadline(a: Action, edited: tuple[datetime | None, date | None] | None) -> _Dl:
    if edited and (edited[0] or edited[1]):
        inst, on = edited
        return _Dl(inst, None if inst else on, ())
    pairs: dict[datetime, str | None] = {}
    if a.deadline:
        pairs[a.deadline] = None
    for c in a.deadline_candidates:
        pairs.setdefault(c.at, c.evidence_id)
    opts = tuple(DeadlineOption(evidence_id=e, at=at) for at, e in sorted(pairs.items()))
    if opts:
        return _Dl(opts[0].at, None, opts if len(opts) > 1 else ())
    return _Dl(None, a.deadline_date, ())


def _deadline_view(dl: _Dl, now: datetime, today: date, tz: ZoneInfo) -> DeadlineView:
    if dl.instant is not None:
        local_day = local_date(dl.instant, tz)
        clock = clock_label(dl.instant, tz, bare_hour=True)
        label = f"By {clock}" if local_day == today else f"By {date_label(local_day)}, {clock}"
        overdue = dl.instant < now
        mins = minutes_floor(dl.instant - now) if overdue else minutes_ceil(dl.instant - now)
        return DeadlineView(
            kind="instant",
            instant=dl.instant,
            label="Confirm deadline" if dl.options else label,
            overdue=overdue,
            minutes_remaining=mins,
            time_risk=overdue or dl.instant - now <= SOON,
            conflict=list(dl.options),
        )
    if dl.on is not None:
        over = dl.on < today
        return DeadlineView(
            kind="date",
            on_date=dl.on,
            label=f"By {date_label(dl.on)}",
            overdue=over,
            time_risk=over,
        )
    return DeadlineView(kind="none")


def _claims(
    a: Action, records: Records, status: dict[str, str], revoked: set[str]
) -> list[ClaimView]:
    out = []
    for eid in a.evidence_ids:
        ev = records.evidence.get(eid)
        if ev is None:
            continue
        hidden = ev.source in revoked
        out.append(
            ClaimView(
                evidence_id=eid,
                source=source_name(ev.source),
                actor=ev.author,
                at=ev.event_time or ev.last_verified,
                observed_only=ev.event_time is None,
                excerpt=None if hidden else ev.excerpt,
                deep_link=None if hidden else ev.deep_link,
                stale=status.get(ev.source, "unconfigured") != "fresh",
                hidden=hidden,
            )
        )
    return out


def _impact(e: _Eff, records: Records) -> str | None:
    a = e.action
    if a.impact:
        return a.impact
    if a.kind == "promise":
        return f"You promised {a.affected_person}." if a.affected_person else None
    pr = records.pull_requests.get(a.pr_ref or "")
    if pr is None or e.verdict is None:
        return None
    who = pr.author or "The author"
    head = f"{who}'s PR #{pr.number}" + (f" on {pr.issue_key}" if pr.issue_key else "")
    if e.verdict.wait is not None and e.verdict.unreviewed:
        hours = int(e.verdict.wait.total_seconds() // 3600)
        text = f"{head} has waited {hours} hours without a human review."
    else:
        text = f"{head}: {e.verdict.label.lower()}."
    if a.direct_request and a.pr_intent == "coordinate":
        text += f" {who} asked you to help find a reviewer."
    elif a.direct_request:
        text += f" {who} asked you to review it."
    return text


def _classify(
    e: _Eff, now: datetime, today: date, tz: ZoneInfo, soon_ids: set[str], viewer: str
) -> tuple[int, str] | None:
    """Band 0-4 and its reason, or None when the item is not eligible for Today."""
    a, dl = e.action, e.dl
    if e.state != "active" or not e.authorized or a.status != "open" or a.owner != viewer:
        return None
    if a.withdrawn_reason:
        return None
    if a.kind == "promise" and (e.p_state != "confirmed" or e.completed):
        return None
    if a.kind == "pr_review" and not (e.verdict and e.verdict.eligible):
        return None
    if a.kind == "capture":
        return (4, "Captured for today") if a.for_date == today else None

    instant, on = dl.instant, dl.on
    if (instant is not None and instant < now) or (on is not None and on < today):
        return 0, "Overdue"
    if instant is not None and now <= instant <= now + SOON:
        mins = minutes_ceil(instant - now)
        return 0, "Due now" if mins == 0 else f"Due in {mins} min"
    if a.kind == "decision" and (a.blocker_count or 0) > 0:
        return 1, f"Decision blocking {a.blocker_count} ticket{'s' if a.blocker_count != 1 else ''}"
    if a.kind == "pr_review" and e.verdict and e.verdict.unreviewed and e.verdict.wait_met:
        return 1, "Waiting 24h+ for a first review and you were asked to help"
    due_today = (instant is not None and local_date(instant, tz) == today) or on == today
    if a.kind != "promise" and due_today:
        return 2, "Deadline today"
    if a.id in soon_ids:
        return 2, "Linked to a meeting starting within 30 minutes"
    if a.kind == "promise":
        return (4, "Promise due today") if due_today else None
    return 3, "Follow-up is due" if (a.kind == "follow_up" or e.woken) else "Direct request"


def derive_today(records: Records, local: LocalOverrides, now: datetime) -> TodayState:
    """Derive the whole Today page from records, local overrides and an explicit clock.

    Args:
        records: Last complete snapshot of every source plus health.
        local: Local completion, snoozes, edits, selection and checkpoints.
        now: Timezone-aware current instant; never read from the system here.

    Returns:
        Everything the UI renders. Deterministic for equal inputs.

    Raises:
        ValueError: If ``now`` is naive.
    """
    now = as_utc(now)
    cfg = records.config
    tz = ZoneInfo(cfg.timezone)
    today = local_date(now, tz)
    sources, status = build_sources(records, now, tz)
    revoked = {h.source for h in records.source_health.values() if h.error_class == "revoked"}

    pr_action = {a.pr_ref: a for a in records.actions.values() if a.pr_ref}
    verdicts: dict[str, PrVerdict] = {}
    for pr in records.pull_requests.values():
        act = pr_action.get(pr.ref)
        direct = bool(
            act and act.direct_request and not act.withdrawn_reason and act.owner == cfg.viewer
        )
        verdicts[pr.ref] = evaluate_pr(
            pr, now, cfg, direct_request=direct, intent=act.pr_intent if act else None
        )

    effs: dict[str, _Eff] = {}
    for a in sorted(records.actions.values(), key=lambda x: x.id):
        ov = local.actions.get(a.id)
        wake = ov.wake_time if ov else None
        state: Literal["active", "deferred", "closed"] = "active"
        woken = False
        if a.status != "open" or (ov and ov.status in ("closed", "dismissed")):
            state = "closed"
        elif ov and ov.status in ("deferred", "waiting"):
            if wake is not None and wake <= now:
                woken = True
            else:
                state = "deferred"
        promise = records.promises.get(a.id) if a.kind == "promise" else None
        p_state: PromiseState | None = promise.state if promise else None
        completed = promise.completed_at if promise else None
        if promise and (dec := local.promises.get(a.id)):
            completed = dec.completed_at or completed
            if dec.state == "confirmed":
                p_state = "confirmed"
            elif dec.evidence_revision in (None, promise.evidence_revision):
                p_state = "dismissed"
        present = [records.evidence[i] for i in a.evidence_ids if i in records.evidence]
        authorized = not present or any(ev.source not in revoked for ev in present)
        effs[a.id] = _Eff(
            action=a,
            title=(ov.title if ov and ov.title else a.title),
            dl=_resolve_deadline(a, (ov.deadline, ov.deadline_date) if ov else None),
            state=state,
            wake=wake,
            waiting_on=ov.waiting_on if ov else None,
            woken=woken,
            promise=promise,
            p_state=p_state,
            completed=completed,
            authorized=authorized,
            verdict=verdicts.get(a.pr_ref) if a.pr_ref else None,
        )

    meetings = list(records.meetings.values())
    links: dict[str, list[str]] = {}
    for m in sorted(meetings, key=lambda x: x.occurrence_id):
        ids = list(m.linked_action_ids)
        ids += [a.id for a in records.actions.values() if a.related_meeting == m.occurrence_id]
        links[m.occurrence_id] = [
            i for i in dict.fromkeys(ids) if i in effs and effs[i].state != "closed"
        ]
    soon_ids = {
        i
        for m in meetings
        if is_busy(m) and now < m.start <= now + PREP_WINDOW
        for i in links[m.occurrence_id]
    }

    ranked: list[_Eff] = []
    for e in effs.values():
        if (res := _classify(e, now, today, tz, soon_ids, cfg.viewer)) is not None:
            e.band, e.reason = res
            ranked.append(e)
    if any(e.action.kind in REQUEST_KINDS for e in ranked):
        ranked = [e for e in ranked if e.action.kind != "capture"]

    def key(e: _Eff) -> tuple[int, bool, float, int, float, str]:
        ts = _due_ts(e.dl, tz)
        return (
            e.band or 0,
            ts is None,
            ts or 0.0,
            -(e.action.blocker_count or 0),
            e.action.created.timestamp(),
            e.action.id,
        )

    ranked.sort(key=key)
    best = ranked[0] if ranked else None

    sel = effs.get(local.view.selected_id or "")
    if sel and not (
        sel.state == "active"
        and sel.authorized
        and sel.action.status == "open"
        and not (sel.action.kind == "promise" and (sel.p_state != "confirmed" or sel.completed))
    ):
        sel = None
    primary = sel or best

    def view(e: _Eff) -> ActionView:
        a = e.action
        dv = _deadline_view(e.dl, now, today, tz)
        claims = _claims(a, records, status, revoked)
        kicker = KICKER[a.kind] + (f" · {dv.label}" if dv.label else "")
        changed = None
        if e.band is None:
            changed = a.withdrawn_reason or "No longer meets the Today criteria"
        return ActionView(
            id=a.id,
            kind=a.kind,
            kicker=kicker,
            title=e.title,
            impact=_impact(e, records),
            suggestion=a.suggestion,
            affected_person=a.affected_person,
            deadline=dv,
            band=e.band,
            is_promise=a.kind == "promise",
            blocker_count=a.blocker_count,
            pr_ref=a.pr_ref,
            pr_label=e.verdict.label if e.verdict else None,
            wait_hours=int(e.verdict.wait.total_seconds() // 3600)
            if e.verdict and e.verdict.wait is not None
            else None,
            prep_meeting_ids=sorted(m for m, ids in links.items() if a.id in ids),
            source_changed=f"Source changed · Review: {changed}" if changed else None,
            why=WhyThis(
                rank_reason=e.reason or "Selected by you",
                claims=claims,
                stale=any(c.stale for c in claims),
            ),
        )

    others = [e for e in ranked if e is not primary and e.action.kind in REQUEST_KINDS]
    switch: SwitchOffer | None = None
    if sel and best and best is not sel and (sel.band is None or (best.band or 0) < sel.band):
        a = best.action
        if a.kind == "promise" and best.dl.instant is not None:
            who = a.affected_person or "Your"
            if best.dl.instant >= now:
                text = (
                    f"{who}'s promise is due in {minutes_ceil(best.dl.instant - now)} min · Review"
                )
            else:
                text = f"{who}'s promise is overdue · Review"
        else:
            text = f"{best.title} · {best.reason} · Review"
        switch = SwitchOffer(action_id=a.id, text=text)

    # promises
    def prow(e: _Eff) -> PromiseRow:
        return PromiseRow(
            action_id=e.action.id,
            recipient=e.promise.recipient if e.promise else None,
            title=e.title,
            deadline=_deadline_view(e.dl, now, today, tz),
            follow_up_date=e.promise.follow_up_date if e.promise else None,
            is_primary=primary is e,
            supporting_words=e.promise.supporting_words if e.promise else None,
            origin=e.promise.origin if e.promise else "manual",
            completed_at=e.completed,
        )

    def pkey(e: _Eff) -> tuple[bool, float, str]:
        ts = _due_ts(e.dl, tz)
        return (ts is None, ts or 0.0, e.action.id)

    prom = [e for e in effs.values() if e.action.kind == "promise" and e.state != "closed"]
    confirmed = sorted((e for e in prom if e.p_state == "confirmed" and not e.completed), key=pkey)
    completed = sorted((e for e in prom if e.p_state == "confirmed" and e.completed), key=pkey)
    suggestions = []
    for e in sorted((e for e in prom if e.p_state == "proposed" and e.authorized), key=pkey):
        ev = records.evidence.get(e.promise.evidence_id or "") if e.promise else None
        suggestions.append(
            SuggestionRow(
                action_id=e.action.id,
                recipient=e.promise.recipient if e.promise else None,
                title=e.title,
                supporting_words=e.promise.supporting_words if e.promise else None,
                deadline=_deadline_view(e.dl, now, today, tz),
                ambiguity=e.promise.ambiguity if e.promise else None,
                source=source_name(ev.source) if ev else None,
                evidence_id=e.promise.evidence_id if e.promise else None,
                evidence_revision=e.promise.evidence_revision if e.promise else None,
            )
        )

    deferred = []
    for e in sorted(
        (e for e in effs.values() if e.state == "deferred"),
        key=lambda x: (x.wake is None, x.wake or now, x.action.id),
    ):
        w = e.wake
        label = None
        if w is not None:
            label = (
                clock_label(w, tz)
                if local_date(w, tz) == today
                else f"{date_label(local_date(w, tz))} {clock_label(w, tz)}"
            )
        after = bool(
            w is not None
            and (
                (e.dl.instant is not None and w >= e.dl.instant)
                or (e.dl.on is not None and local_date(w, tz) > e.dl.on)
            )
        )
        deferred.append(
            DeferredRow(
                action_id=e.action.id,
                title=e.title,
                wake_time=w,
                wake_label=label,
                waiting_on=e.waiting_on,
                wake_after_deadline=after,
            )
        )

    # FYIs and unclassified
    used = {i for a in records.actions.values() for i in a.evidence_ids}
    loose: list[Evidence] = [
        ev
        for ev in sorted(records.evidence.values(), key=lambda x: x.id)
        if ev.id not in used and ev.source not in revoked
    ]
    fyis = [ev for ev in loose if ev.classification == "fyi"]
    groups: dict[str, int] = {}
    for ev in fyis:
        groups[ev.fyi_group or "Other"] = groups.get(ev.fyi_group or "Other", 0) + 1
    fyi = FyiState(
        count=len(fyis),
        groups=[FyiGroup(label=k, count=v) for k, v in sorted(groups.items())],
        evidence_ids=[ev.id for ev in fyis],
    )
    needs_review = sum(1 for ev in loose if ev.classification == "unclassified")

    prep = {m: ids for m, ids in links.items()}
    agenda = build_agenda(
        meetings, now, tz, calendar_status=status.get("outlook-calendar", "unconfigured"), prep=prep
    )

    on_today = {e.action.pr_ref for e in ranked if e.action.pr_ref}
    team = build_team(records, verdicts, {r for r in on_today if r}, status)

    open_promises = [
        (
            e.action.id,
            f"You still owe {e.promise.recipient if e.promise and e.promise.recipient else 'someone'}: {e.title}",
        )
        for e in confirmed
    ]
    since = derive_since(records, local, now, tz, open_promises)

    empty: Literal["open", "clear", "unverified"] = "open"
    empty_text = None
    if primary is None:
        if sources.all_current:
            empty, empty_text = "clear", "No open requests"
        else:
            empty, empty_text = "unverified", f"Cannot confirm you are clear. {sources.line}"

    woken = [
        e.action.id
        for e in effs.values()
        if e.woken and e.state == "active" and e.action.id not in local.woken_acked
    ]
    return TodayState(
        as_of=now,
        timezone=cfg.timezone,
        local_date=today,
        revision=content_revision(records),
        team_name=cfg.team,
        primary=view(primary) if primary else None,
        secondary=[view(e) for e in others[:SECONDARY_SHOWN]],
        more=[view(e) for e in others[SECONDARY_SHOWN:]],
        remaining_count=len(others),
        more_count=max(0, len(others) - SECONDARY_SHOWN),
        switch_offer=switch,
        woken=woken,
        empty_state=empty,
        empty_text=empty_text,
        agenda=agenda,
        promises=PromisesState(
            shown_limit=PROMISE_SHOWN_LIMIT,
            confirmed=[prow(e) for e in confirmed],
            completed=[prow(e) for e in completed],
            suggestions=suggestions,
        ),
        deferred=deferred,
        fyi=fyi,
        needs_review_count=needs_review,
        team=team,
        sources=sources,
        since=since,
        selected_id=primary.action.id if primary else None,
    )
