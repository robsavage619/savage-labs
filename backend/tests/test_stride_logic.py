"""STRIDE milestone 1: ranking, PR eligibility, deadlines, day math, staleness, agenda edges."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from shc.stride.derive import derive_today
from shc.stride.fixture import PR218, demo_local, demo_now, demo_records, t
from shc.stride.models import (
    Action,
    ActionOverride,
    Config,
    DeadlineCandidate,
    LocalOverrides,
    LocalView,
    Meeting,
    Promise,
    PromiseDecision,
    PullRequest,
    Records,
    SourceHealth,
)
from shc.stride.pr import evaluate_pr
from shc.stride.sources import health_status
from shc.stride.store import SyncBatch, apply_sync
from shc.stride.timeutil import day_minutes, local_date

LA = ZoneInfo("America/Los_Angeles")
CFG = Config()


def _act(ident: str, kind: str = "request", **kw) -> Action:
    kw.setdefault("created", t(8, 0))
    return Action(id=ident, kind=kind, title=ident, **kw)  # type: ignore[arg-type]


def _recs(*actions: Action, promises: list[Promise] | None = None, **extra) -> Records:
    return Records(
        actions={a.id: a for a in actions},
        promises={p.action_id: p for p in promises or []},
        **extra,
    )


def _order(records: Records, now: datetime, local: LocalOverrides | None = None) -> list[str]:
    s = derive_today(records, local or LocalOverrides(), now)
    return [x.id for x in [s.primary, *s.secondary, *s.more] if x]


# ------------------------------------------------------------------ PR eligibility table

READY = t(9, 12) - timedelta(hours=30)


def _pr(**kw) -> PullRequest:
    base = {"repo": "r", "number": 1, "ready_at": READY, "author": "Jo"}
    return PullRequest(**{**base, **kw})


@pytest.mark.parametrize(
    ("pr", "direct", "intent", "rotation", "label", "eligible"),
    [
        (_pr(state="draft"), True, None, False, "Draft", False),
        (_pr(state="closed"), True, None, False, "Closed", False),
        (_pr(state="merged"), True, None, False, "Closed", False),
        (_pr(coverage_complete=False), True, None, False, "Review status unknown", False),
        (_pr(), False, None, False, "Needs a reviewer", False),
        (_pr(), True, "coordinate", False, "Needs a reviewer", True),
        (_pr(), False, None, True, "Needs a reviewer", True),
        (_pr(requested_reviewers=["Sam"]), True, "review", False, "Awaiting review", True),
        (_pr(requested_reviewers=["Sam"]), True, "coordinate", False, "Awaiting review", False),
        (_pr(requested_reviewers=["Sam"]), False, None, True, "Awaiting review", False),
        (_pr(requested_reviewers=["rob"]), False, None, False, "Awaiting review", True),
        (
            _pr(requested_reviewers=["rob"], ready_at=t(9, 12) - timedelta(hours=10)),
            False,
            None,
            False,
            "Awaiting review",
            False,
        ),
        (
            _pr(requested_reviewers=["rob"], history_complete=False),
            False,
            None,
            False,
            "Awaiting review",
            False,
        ),
        (
            _pr(first_human_review_at=t(8, 0), changes_requested=True),
            False,
            None,
            False,
            "Waiting on author",
            False,
        ),
        (
            _pr(first_human_review_at=t(8, 0), changes_requested=True),
            True,
            None,
            False,
            "Waiting on author",
            True,
        ),
        (
            _pr(first_human_review_at=t(8, 0), changes_requested=True, author_responded=True),
            True,
            None,
            False,
            "In review",
            False,
        ),
        (
            _pr(first_human_review_at=t(8, 0), checks_failing=True),
            False,
            None,
            False,
            "Checks failing",
            False,
        ),
        (
            _pr(first_human_review_at=t(8, 0), checks_failing=True),
            True,
            None,
            False,
            "Checks failing",
            True,
        ),
        (_pr(first_human_review_at=t(8, 0)), True, None, False, "In review", False),
    ],
)
def test_stride_pr_eligibility_table_row(pr, direct, intent, rotation, label, eligible) -> None:
    cfg = CFG.model_copy(update={"owns_review_rotation": rotation})
    v = evaluate_pr(pr, t(9, 12), cfg, direct_request=direct, intent=intent)
    assert (v.label, v.eligible) == (label, eligible)


def test_stride_pr_unknown_wait_is_none_not_zero() -> None:
    v = evaluate_pr(_pr(ready_at=None), t(9, 12), CFG, direct_request=True, intent="coordinate")
    assert v.wait is None and not v.wait_met


def test_stride_pr_under_24h_direct_ask_is_band_three_not_one() -> None:
    fresh = _pr(ready_at=t(9, 12) - timedelta(hours=3))
    records = _recs(
        _act("B", "pr_review", pr_ref=fresh.ref, pr_intent="coordinate"),
        pull_requests={fresh.ref: fresh},
    )
    s = derive_today(records, LocalOverrides(), t(9, 12))
    assert s.primary is not None and s.primary.band == 3
    old = derive_today(
        records.model_copy(update={"pull_requests": {fresh.ref: _pr()}}), LocalOverrides(), t(9, 12)
    )
    assert old.primary is not None and old.primary.band == 1


# ----------------------------------------------------------------------- bands and ties


def test_stride_band_order_zero_to_four_and_captures_yield() -> None:
    now = t(9, 12)
    records = _recs(
        _act("b0", deadline=t(8, 0)),
        _act("b1", "decision", blocker_count=1),
        _act("b2", deadline=t(17, 0)),
        _act("b3"),
        _act("b4", "promise", deadline=t(18, 0)),
        _act("cap", "capture", for_date=date(2026, 12, 15)),
        promises=[Promise(action_id="b4", recipient="Lee", state="confirmed")],
    )
    s = derive_today(records, LocalOverrides(), now)
    assert [x.id for x in [s.primary, *s.secondary, *s.more] if x] == ["b0", "b1", "b2", "b3"]
    assert [x.band for x in [s.primary, *s.secondary, *s.more] if x] == [0, 1, 2, 3]
    assert s.remaining_count == 3 and s.more_count == 1
    only = _recs(
        _act("b4", "promise", deadline=t(18, 0)),
        _act("cap", "capture", for_date=date(2026, 12, 15)),
        promises=[Promise(action_id="b4", recipient="Lee", state="confirmed")],
    )
    p = derive_today(only, LocalOverrides(), now)
    assert (
        p.primary is not None
        and p.primary.id == "b4"
        and p.secondary == []
        and p.remaining_count == 0
    )


def test_stride_band_zero_is_inclusive_at_sixty_minutes() -> None:
    for minutes, band in ((60, 0), (61, 2)):
        a = _act("x", deadline=t(9, 12) + timedelta(minutes=minutes))
        s = derive_today(_recs(a), LocalOverrides(), t(9, 12))
        assert s.primary is not None and s.primary.band == band


def test_stride_sort_within_band_due_then_blockers_then_age_then_id() -> None:
    d = t(17, 0)
    records = _recs(
        _act("e", deadline=d, blocker_count=1, created=t(8, 0)),
        _act("d", deadline=d, blocker_count=1, created=t(8, 0)),
        _act("c", deadline=d, blocker_count=1, created=t(7, 0)),
        _act("b", deadline=d, blocker_count=3, created=t(9, 0)),
        _act("a", deadline=t(16, 0), created=t(9, 0)),
    )
    assert _order(records, t(9, 12)) == ["a", "b", "c", "d", "e"]


def test_stride_missing_deadline_sorts_last_in_band_three() -> None:
    records = _recs(
        _act("none"),
        _act("later", deadline=t(12, 0, 16)),
        _act("date", deadline_date=date(2026, 12, 18)),
    )
    assert _order(records, t(9, 12)) == ["later", "date", "none"]


def test_stride_meeting_prep_within_30_minutes_lifts_to_band_two() -> None:
    soon = Meeting(
        event_id="M",
        occurrence_id="M1",
        start=t(9, 40),
        end=t(10, 0),
        title="x",
        linked_action_ids=["q"],
    )
    records = _recs(_act("q"), _act("plain"), meetings={"M1": soon})
    s = derive_today(records, LocalOverrides(), t(9, 12))
    assert s.primary is not None and (s.primary.id, s.primary.band) == ("q", 2)
    assert s.primary.prep_meeting_ids == ["M1"]
    edge = derive_today(records, LocalOverrides(), t(9, 10))
    assert edge.primary is not None and edge.primary.band == 2
    assert derive_today(records, LocalOverrides(), t(9, 9)).primary.band == 3  # type: ignore[union-attr]


def test_stride_future_deferred_and_unconfirmed_are_excluded() -> None:
    records = _recs(
        _act("later", "promise", deadline=t(9, 0, 16)),
        _act("undated", "promise"),
        _act("fyi-ish", "request", status="dismissed"),
        _act("snoozed"),
        promises=[
            Promise(action_id="later", state="confirmed"),
            Promise(action_id="undated", state="confirmed"),
        ],
    )
    local = LocalOverrides(
        actions={"snoozed": ActionOverride(status="deferred", wake_time=t(12, 0))}
    )
    s = derive_today(records, local, t(9, 12))
    assert s.primary is None and [d.action_id for d in s.deferred] == ["snoozed"]
    assert [p.action_id for p in s.promises.confirmed] == ["later", "undated"]


def test_stride_selected_item_survives_losing_eligibility_with_source_changed() -> None:
    records = demo_records()
    b = records.actions["B"].model_copy(
        update={"direct_request": False, "withdrawn_reason": "Jo withdrew the ask"}
    )
    records = records.model_copy(update={"actions": {**records.actions, "B": b}})
    local = LocalOverrides(view=LocalView(selected_id="B"))
    s = derive_today(records, local, demo_now())
    assert s.primary is not None and s.primary.id == "B"
    assert s.primary.source_changed == "Source changed · Review: Jo withdrew the ask"
    assert s.switch_offer is not None and s.switch_offer.action_id == "A"


# ------------------------------------------------------------------------- deadlines


def test_stride_date_only_deadline_never_gets_an_hour_and_overdues_next_local_day() -> None:
    records = _recs(
        _act("S", "promise", deadline_date=date(2026, 12, 17)),
        promises=[Promise(action_id="S", recipient="Lee", state="confirmed")],
    )
    on_day = derive_today(records, LocalOverrides(), datetime(2026, 12, 17, 23, 59, tzinfo=LA))
    p = on_day.primary
    assert p is not None and p.band == 4 and not p.deadline.overdue
    assert p.deadline.kind == "date" and p.deadline.instant is None
    assert p.deadline.label == "By Thursday Dec 17" and "AM" not in p.deadline.label
    nxt = derive_today(records, LocalOverrides(), datetime(2026, 12, 18, 0, 0, tzinfo=LA))
    assert nxt.primary is not None and nxt.primary.band == 0 and nxt.primary.deadline.overdue
    early = derive_today(records, LocalOverrides(), datetime(2026, 12, 16, 12, 0, tzinfo=LA))
    assert early.primary is None


def test_stride_conflicting_deadlines_show_both_and_use_earliest_for_visibility() -> None:
    a = _act(
        "Q",
        deadline_candidates=[
            DeadlineCandidate(evidence_id="e1", at=t(10, 0)),
            DeadlineCandidate(evidence_id="e2", at=t(14, 0)),
        ],
    )
    s = derive_today(_recs(a), LocalOverrides(), t(8, 0))
    dl = s.primary.deadline  # type: ignore[union-attr]
    assert dl.label == "Confirm deadline" and [o.evidence_id for o in dl.conflict] == ["e1", "e2"]
    assert dl.instant == t(10, 0)
    edited = LocalOverrides(actions={"Q": ActionOverride(deadline=t(15, 0))})
    fixed = derive_today(_recs(a), edited, t(8, 0)).primary.deadline  # type: ignore[union-attr]
    assert fixed.conflict == [] and fixed.instant == t(15, 0)


def test_stride_promise_decisions_confirm_and_dismiss_per_evidence_revision() -> None:
    base = demo_records()
    local = LocalOverrides(promises={"S1": PromiseDecision(state="dismissed", evidence_revision=1)})
    assert derive_today(base, local, demo_now()).promises.suggestions == []
    newer = base.promises["S1"].model_copy(update={"evidence_revision": 2})
    again = base.model_copy(update={"promises": {**base.promises, "S1": newer}})
    assert [x.action_id for x in derive_today(again, local, demo_now()).promises.suggestions] == [
        "S1"
    ]
    yes = LocalOverrides(promises={"S1": PromiseDecision(state="confirmed")})
    s = derive_today(base, yes, demo_now())
    row = next(p for p in s.promises.confirmed if p.action_id == "S1")
    assert (
        row.deadline.kind == "date"
        and row.deadline.instant is None
        and s.promises.suggestions == []
    )
    done = LocalOverrides(promises={"P2": PromiseDecision(state="confirmed", completed_at=t(9, 0))})
    d = derive_today(base, done, demo_now())
    assert [p.action_id for p in d.promises.completed] == ["P2"]
    assert [p.action_id for p in d.promises.confirmed] == ["P1"]


# --------------------------------------------------------------------- day and DST math


def test_stride_day_length_across_dst() -> None:
    assert day_minutes(date(2026, 3, 8), LA) == 23 * 60
    assert day_minutes(date(2026, 11, 1), LA) == 25 * 60
    assert day_minutes(date(2026, 12, 15), LA) == 24 * 60


def test_stride_wait_across_fall_back_counts_real_elapsed_time() -> None:
    ready = datetime(2026, 11, 1, 0, 30, tzinfo=LA)
    now = datetime(2026, 11, 1, 3, 30, tzinfo=LA)
    assert now.fold == 0 and (now - ready) == timedelta(hours=3)  # the stdlib trap
    v = evaluate_pr(_pr(ready_at=ready), now, CFG, direct_request=True, intent="coordinate")
    assert v.wait == timedelta(hours=4)
    spring = evaluate_pr(
        _pr(ready_at=datetime(2026, 3, 7, 23, 0, tzinfo=LA)),
        datetime(2026, 3, 8, 4, 0, tzinfo=LA),
        CFG,
        direct_request=True,
        intent=None,
    )
    assert spring.wait == timedelta(hours=4)


def test_stride_midnight_changes_local_day_but_never_moves_a_deadline() -> None:
    a = _act("Z", deadline=datetime(2026, 12, 16, 16, 0, tzinfo=LA))
    records = _recs(a)
    before = derive_today(records, LocalOverrides(), datetime(2026, 12, 15, 23, 59, tzinfo=LA))
    after = derive_today(records, LocalOverrides(), datetime(2026, 12, 16, 0, 1, tzinfo=LA))
    assert before.local_date == date(2026, 12, 15) and after.local_date == date(2026, 12, 16)
    assert before.primary.deadline.instant == after.primary.deadline.instant  # type: ignore[union-attr]
    assert (before.primary.band, after.primary.band) == (3, 2)  # type: ignore[union-attr]
    assert local_date(datetime(2026, 12, 16, 7, 59, tzinfo=ZoneInfo("UTC")), LA) == date(
        2026, 12, 15
    )


def test_stride_naive_now_is_rejected() -> None:
    with pytest.raises(ValueError, match="naive"):
        derive_today(Records(), LocalOverrides(), datetime(2026, 12, 15, 9, 12))


# ------------------------------------------------------------------ staleness and health


def test_stride_stale_after_two_missed_cycles_or_known_error() -> None:
    h = SourceHealth(source="jira", last_complete_success=t(9, 10), refresh_interval_minutes=5)
    assert health_status(h, t(9, 20)) == "fresh"
    assert health_status(h, t(9, 21)) == "stale"
    assert health_status(h.model_copy(update={"error_class": "server"}), t(9, 11)) == "error"
    assert (
        health_status(h.model_copy(update={"last_complete_success": None}), t(9, 11))
        == "unavailable"
    )


def test_stride_clear_queue_only_claimed_while_sources_are_fresh() -> None:
    records = demo_records()
    local = LocalOverrides(
        actions={k: ActionOverride(status="closed") for k in ("A", "B", "C", "P1", "P2")}
    )
    clear = derive_today(records, local, t(9, 12))
    assert clear.empty_state == "clear" and clear.empty_text == "No open requests"
    stale = derive_today(records, local, t(9, 30))
    assert stale.empty_state == "unverified" and "need attention" in (stale.empty_text or "")
    assert stale.team.stale
    cut = apply_sync(
        records, SyncBatch(source="slack", observed_at=t(9, 11), error_class="revoked")
    )
    disc = derive_today(cut, local, t(9, 12))
    assert disc.empty_state == "unverified"
    assert next(r for r in disc.sources.rows if r.source == "slack").status == "revoked"


def test_stride_partial_batch_changes_only_health() -> None:
    records = demo_records()
    bad = apply_sync(records, SyncBatch(source="github", observed_at=t(9, 20), complete=False))
    assert bad.pull_requests == records.pull_requests and bad.evidence == records.evidence
    assert bad.source_health["github:acct"].partial
    ok = apply_sync(
        bad,
        SyncBatch(
            source="github",
            observed_at=t(9, 25),
            scope_fingerprint="fp-gh-1",
            pull_requests=list(records.pull_requests.values()),
        ),
    )
    assert not ok.source_health["github:acct"].partial
    assert ok.source_health["github:acct"].last_complete_success == t(9, 25)


def test_stride_complete_snapshot_reconciles_deletions_but_keeps_other_sources() -> None:
    records = demo_records()
    gone = apply_sync(
        records,
        SyncBatch(
            source="github",
            observed_at=t(9, 20),
            scope_fingerprint="fp-gh-1",
            pull_requests=[records.pull_requests[PR218]],
        ),
    )
    assert list(gone.pull_requests) == [PR218]
    assert len(gone.issues) == 16 and len(gone.meetings) == 2


# ---------------------------------------------------------------------------- agenda


def _meet(ident: str, start: datetime, end: datetime, **kw) -> Meeting:
    return Meeting(event_id=ident, occurrence_id=ident, start=start, end=end, title=ident, **kw)


def test_stride_agenda_half_open_back_to_back_and_ignored_events() -> None:
    records = demo_records()
    extra = {
        m.occurrence_id: m
        for m in [
            _meet("b2b", t(9, 45), t(9, 55)),
            _meet("declined", t(9, 15), t(9, 25), response="declined"),
            _meet("free", t(9, 15), t(9, 25), availability="free"),
            _meet("canceled", t(9, 15), t(9, 25), canceled=True),
            _meet("allday", t(0, 0), t(23, 59), all_day=True),
        ]
    }
    records = records.model_copy(update={"meetings": {**records.meetings, **extra}})
    at_start = derive_today(records, demo_local(), t(9, 12))
    assert at_start.agenda.minutes_until_next == 18 and at_start.agenda.open_after_minutes == 35
    assert at_start.agenda.all_day == ["allday"] and at_start.agenda.conflicts == []
    boundary = derive_today(records, demo_local(), t(9, 45))
    assert boundary.agenda.state == "in_meeting" and [
        m.occurrence_id for m in boundary.agenda.current
    ] == ["b2b"]
    assert boundary.agenda.minutes_until_next is None


def test_stride_agenda_hides_private_titles_and_flags_tentative() -> None:
    records = demo_records()
    extra = Meeting(
        event_id="priv",
        occurrence_id="priv",
        start=t(9, 20),
        end=t(9, 25),
        title="secret-phrase",
        private=True,
        response="tentative",
    )
    records = records.model_copy(update={"meetings": {**records.meetings, "priv": extra}})
    s = derive_today(records, demo_local(), t(9, 12))
    first = s.agenda.next_two[0]
    assert first.title == "Private event" and first.tentative and first.private
    assert s.agenda.headline == "8 min until Private event"
    assert "secret-phrase" not in s.model_dump_json()
