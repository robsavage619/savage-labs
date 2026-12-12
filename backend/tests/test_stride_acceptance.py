"""STRIDE milestone 1: acceptance tests 01-05, 12, 18, 21, 22 at the logic level."""

from __future__ import annotations

from shc.stride.derive import derive_today
from shc.stride.fixture import PR218, demo_batches, demo_local, demo_now, demo_records, t
from shc.stride.models import ActionOverride, LocalOverrides, LocalView, Meeting
from shc.stride.since import acknowledge, initial_checkpoints
from shc.stride.store import SyncBatch, apply_sync


def _state(records=None, local=None, now=None):
    return derive_today(records or demo_records(), local or demo_local(), now or demo_now())


def _set_b(records, **updates):
    b = records.actions["B"].model_copy(update=updates)
    return records.model_copy(update={"actions": {**records.actions, "B": b}})


def _pr(records, **updates):
    pr = records.pull_requests[PR218].model_copy(update=updates)
    return records.model_copy(update={"pull_requests": {**records.pull_requests, PR218: pr}})


def test_stride_01_fixture_loads_once_and_ranks_a_then_b_then_c() -> None:
    records = demo_records()
    again = records
    for batch in demo_batches():
        again = apply_sync(again, batch)
    assert again == records

    s = _state(records)
    assert s.primary is not None and s.primary.id == "A"
    assert s.primary.kicker == "Decide · By 10 AM"
    assert [x.id for x in s.secondary] == ["B", "C"]
    assert s.remaining_count == 2 and s.more_count == 0
    assert [p.action_id for p in s.promises.confirmed] == ["P1", "P2"]
    assert [p.action_id for p in s.promises.suggestions] == ["S1"]
    assert s.fyi.count == 16
    assert sorted((g.label, g.count) for g in s.fyi.groups) == [
        ("Build notifications", 12),
        ("Newsletters", 4),
    ]
    used = {i for a in records.actions.values() for i in a.evidence_ids}
    assert not used & set(s.fyi.evidence_ids)
    assert len(records.evidence) == len(set(records.evidence))
    ids = [s.primary.id, *[x.id for x in s.secondary], *[p.action_id for p in s.promises.confirmed]]
    assert len(ids) == len(set(ids))


def test_stride_01_why_this_cites_every_source_for_a() -> None:
    s = _state()
    assert s.primary is not None
    claims = {c.evidence_id: c for c in s.primary.why.claims}
    assert claims["slack:acct:A-maya"].excerpt == "Can we hold at 5% for QA?"
    assert claims["outlook-mail:acct:A-qa"].actor == "QA lead"
    assert claims["jira:acct:PAY-81"].excerpt == "Blocked on rollout scope"
    assert all(c.deep_link and not c.stale and not c.hidden for c in claims.values())
    assert s.primary.why.rank_reason == "Due in 48 min"


def test_stride_02_clock_walk_and_deferred_returns_exactly_once() -> None:
    records = demo_records()
    local = LocalOverrides(actions={"A": ActionOverride(status="deferred", wake_time=t(9, 45))})
    s = derive_today(records, local, t(9, 12))
    assert s.agenda.headline == "18 min until standup" and s.agenda.open_after_minutes == 45
    assert [d.action_id for d in s.deferred] == ["A"]
    assert s.deferred[0].wake_label == "9:45 AM" and not s.deferred[0].wake_after_deadline
    assert s.primary is not None and s.primary.id == "B"

    assert derive_today(records, local, t(9, 29)).agenda.headline == "1 min until standup"
    mid = derive_today(records, local, t(9, 30))
    assert mid.agenda.state == "in_meeting" and mid.agenda.headline == "In standup, ends 9:45 AM"

    at_945 = derive_today(records, local, t(9, 45))
    assert at_945.agenda.headline == "45 min until 1:1 with Jo"
    assert at_945.woken == ["A"] and at_945.deferred == []
    queued = [x.id for x in [at_945.primary, *at_945.secondary, *at_945.more] if x]
    assert queued.count("A") == 1

    late = derive_today(records, local, t(10, 2))
    assert late.woken == ["A"] and late.primary is not None and late.primary.id == "A"
    acked = local.model_copy(update={"woken_acked": ["A"]})
    again = derive_today(records, acked, t(10, 2))
    assert again.woken == [] and again.primary is not None and again.primary.id == "A"


def test_stride_02_wake_at_or_after_deadline_is_flagged() -> None:
    local = LocalOverrides(actions={"A": ActionOverride(status="deferred", wake_time=t(10, 0))})
    assert _state(local=local).deferred[0].wake_after_deadline


def test_stride_03_closed_a_then_reload_at_0930() -> None:
    records = demo_records()
    closed = LocalOverrides(actions={"A": ActionOverride(status="closed")})
    first = derive_today(records, closed, t(9, 12))
    assert first.primary is not None and first.primary.id == "B"
    assert [x.id for x in first.secondary] == ["C"]

    fresh = derive_today(records, closed, t(9, 30))
    assert fresh.primary is not None and fresh.primary.id == "P1"
    assert fresh.primary.is_promise and fresh.primary.band == 0
    assert [p.action_id for p in fresh.promises.confirmed if p.is_primary] == ["P1"]
    assert "P1" not in [x.id for x in fresh.secondary + fresh.more]
    assert fresh.remaining_count == 2

    reading = closed.model_copy(update={"view": LocalView(selected_id="B", open_draft_for="B")})
    held = derive_today(records, reading, t(9, 30))
    assert held.primary is not None and held.primary.id == "B"
    assert held.switch_offer is not None
    assert held.switch_offer.action_id == "P1"
    assert held.switch_offer.text == "Jo's promise is due in 60 min · Review"


def test_stride_03_selection_ends_on_done_or_defer() -> None:
    records = demo_records()
    view = LocalView(selected_id="B")
    for status in ("closed", "deferred"):
        local = LocalOverrides(
            view=view, actions={"B": ActionOverride(status=status, wake_time=t(12, 0))}
        )
        s = derive_today(records, local, t(9, 12))
        assert s.primary is not None and s.primary.id == "A"


def test_stride_04_overlapping_meeting_gap_before_jo_is_30() -> None:
    base = demo_records()
    extra = Meeting(
        event_id="E3", occurrence_id="E3@2026-12-15", start=t(9, 40), end=t(10, 0), title="sync"
    )
    records = apply_sync(
        base,
        SyncBatch(
            source="outlook-calendar",
            observed_at=t(9, 11),
            scope_fingerprint="fp-cal-1",
            meetings=[*base.meetings.values(), extra],
        ),
    )
    for now in (t(9, 12), t(9, 15), t(9, 20)):
        s = derive_today(records, demo_local(), now)
        assert s.agenda.open_after_minutes == 30
        assert s.agenda.minutes_until_next is None or s.agenda.minutes_until_next > 0
    in_meeting = apply_sync(
        records,
        SyncBatch(
            source="outlook-calendar",
            observed_at=t(9, 34),
            scope_fingerprint="fp-cal-1",
            meetings=list(records.meetings.values()),
        ),
    )
    for now in (t(9, 35), t(9, 42)):
        assert derive_today(in_meeting, demo_local(), now).agenda.open_after_minutes == 30
    records = in_meeting
    assert derive_today(records, demo_local(), t(9, 35)).agenda.busy_until == t(10, 0)
    assert derive_today(records, demo_local(), t(9, 12)).agenda.conflicts == [
        ("E1@2026-12-15", "E3@2026-12-15")
    ]


def test_stride_05_review_218_then_replay_keeps_totals() -> None:
    records = demo_records()
    reviewed = _pr(records, first_human_review_at=t(9, 20), revision=2, requested_reviewers=["Sam"])
    batch = SyncBatch(
        source="github",
        observed_at=t(9, 25),
        scope_fingerprint="fp-gh-1",
        pull_requests=list(reviewed.pull_requests.values()),
    )
    once = apply_sync(records, batch)
    twice = apply_sync(once, batch)
    assert twice == once
    s = derive_today(once, demo_local(), t(9, 26))
    assert s.team.strip == [
        "9 / 16 tickets done",
        "2 blocked on scope",
        "3 PRs in review",
        "None waiting",
    ]
    assert s.team.metrics[3].state == "none" and s.team.metrics[3].value is None
    assert derive_today(twice, demo_local(), t(9, 26)) == s
    assert "B" not in [x.id for x in [s.primary, *s.secondary, *s.more] if x]
    stale_replay = apply_sync(
        once,
        SyncBatch(
            source="github",
            observed_at=t(9, 25),
            scope_fingerprint="fp-gh-1",
            pull_requests=[records.pull_requests[PR218]],
        ),
    )
    assert stale_replay.pull_requests[PR218].first_human_review_at == t(9, 20)


def test_stride_12_failed_refresh_expired_access_and_no_confident_free_time() -> None:
    records = demo_records()
    before = _state(records)
    broken = apply_sync(records, SyncBatch(source="jira", observed_at=t(9, 20), complete=False))
    s = derive_today(broken, demo_local(), t(9, 21))
    assert s.team.strip == before.team.strip
    assert s.team.metrics[0].value == 9 and not s.sources.all_current
    row = next(r for r in s.sources.rows if r.source == "jira")
    assert row.status == "partial" and row.warning is not None
    assert row.last_complete_success == t(9, 10)

    revoked = apply_sync(
        records, SyncBatch(source="outlook-calendar", observed_at=t(9, 20), error_class="revoked")
    )
    revoked = apply_sync(
        revoked, SyncBatch(source="outlook-mail", observed_at=t(9, 20), error_class="revoked")
    )
    r = derive_today(revoked, demo_local(), t(9, 21))
    assert r.agenda.state == "unavailable" and r.agenda.open_after_minutes is None
    assert r.agenda.free_time_suppressed
    assert r.primary is not None and r.primary.id == "A"
    mail = next(c for c in r.primary.why.claims if c.evidence_id == "outlook-mail:acct:A-qa")
    assert mail.hidden and mail.excerpt is None and mail.deep_link is None
    assert "C" not in [x.id for x in r.secondary + r.more]
    assert r.fyi.count == 12
    assert r.empty_state == "open"


def test_stride_12_no_data_is_unavailable_not_zero() -> None:
    from shc.stride.models import Records

    s = derive_today(Records(), demo_local(), demo_now())
    assert s.team.sprint is None and s.team.empty_text == "Unavailable"
    assert all(m.value is None and m.state == "unavailable" for m in s.team.metrics)
    assert s.empty_state == "unverified"


def test_stride_18_every_total_reconciles_to_contributing_ids() -> None:
    records = demo_records()
    s = _state(records)
    done, blocked, prs, wait = s.team.metrics
    assert done.contributing_ids == [f"PAY-{n}" for n in range(61, 70)]
    assert blocked.contributing_ids == ["PAY-81", "PAY-84"] and blocked.qualifier == "on scope"
    assert prs.contributing_ids == [f"checkout-web#{n}" for n in (218, 219, 220)]
    assert wait.contributing_ids == [PR218] and wait.value == 26
    assert len(records.issues) == 16 and done.denominator == 16
    for i in done.contributing_ids + blocked.contributing_ids:
        assert i in records.issues
    for ref in prs.contributing_ids:
        assert ref in records.pull_requests
    assert [r.ref for r in s.team.pull_requests] == prs.contributing_ids


def test_stride_18_unknown_stays_distinct_from_zero() -> None:
    records = _pr(demo_records(), ready_at=None)
    wait = _state(records).team.metrics[3]
    assert wait.state == "unknown" and wait.value is None and wait.text == "Wait unknown"
    odd = records.issues["PAY-88"].model_copy(update={"status": "unknown"})
    records = records.model_copy(update={"issues": {**records.issues, "PAY-88": odd}})
    done = _state(records).team.metrics[0]
    assert done.unmapped_ids == ["PAY-88"] and done.value == 9
    reasons = records.issues["PAY-84"].model_copy(update={"blocked_reason_key": "vendor"})
    mixed = records.model_copy(update={"issues": {**records.issues, "PAY-84": reasons}})
    assert _state(mixed).team.metrics[1].text == "2 blocked"


def test_stride_21_removing_jos_request_drops_b_from_today_but_not_delivery() -> None:
    records = demo_records()
    base = _state(records)
    gone = _state(_set_b(records, direct_request=False))
    queued = [x.id for x in [gone.primary, *gone.secondary, *gone.more] if x]
    assert "B" not in queued
    row = next(r for r in gone.team.pull_requests if r.ref == PR218)
    assert row.label == "Needs a reviewer" and row.wait_hours == 26 and not row.on_today
    assert gone.team.strip == base.team.strip
    back = _state(_set_b(_set_b(records, direct_request=False), direct_request=True))
    queued = [x.id for x in [back.primary, *back.secondary, *back.more] if x]
    assert queued.count("B") == 1
    assert next(r for r in back.team.pull_requests if r.ref == PR218).on_today


def test_stride_22_checkpoint_groups_changes_and_advances_only_displayed() -> None:
    records = demo_records()
    local = LocalOverrides(
        checkpoints=initial_checkpoints(records, t(9, 10)),
        view=LocalView(resume_note="Resume with Maya's reply"),
    )
    quiet = derive_today(records, local, t(9, 12))
    assert quiet.since.state == "valid" and quiet.since.count == 0
    assert any(w.entity_id == "promise:P1" for w in quiet.since.still_waiting)

    unblocked = [
        i.model_copy(update={"status": "in_progress", "revision": 2})
        for i in (records.issues["PAY-81"], records.issues["PAY-84"])
    ]
    batch = SyncBatch(
        source="jira",
        observed_at=t(9, 40),
        scope_fingerprint="fp-jira-24",
        issues=[i for i in records.issues.values() if i.key not in ("PAY-81", "PAY-84")]
        + unblocked,
        sprint=records.sprint,
    )
    after = apply_sync(records, batch)
    s1 = derive_today(after, local, t(9, 41))
    assert s1.since.count == 1 and s1.since.label == "Since you last checked · 1 change"
    assert s1.since.moved_forward[0].text == "PAY-81 and PAY-84 left Blocked"
    assert s1.since.moved_forward[0].entity_ids == ["jira:PAY-81", "jira:PAY-84"]
    assert s1.since.resume_note == "Resume with Maya's reply"
    assert all("PAY-8" not in w.text for w in s1.since.still_waiting)
    assert any(w.entity_id == "promise:P1" for w in s1.since.still_waiting)

    done = after.issues["PAY-88"].model_copy(update={"status": "done", "revision": 2})
    later = apply_sync(
        after,
        SyncBatch(
            source="jira",
            observed_at=t(9, 44),
            scope_fingerprint="fp-jira-24",
            sprint=records.sprint,
            issues=[i for i in after.issues.values() if i.key != "PAY-88"] + [done],
        ),
    )
    acked = local.model_copy(update={"checkpoints": acknowledge(local, s1.since, t(9, 45))})
    s2 = derive_today(later, acked, t(9, 46))
    assert s2.since.count == 1 and s2.since.moved_forward[0].text == "PAY-88 done"
    replay = apply_sync(
        later,
        SyncBatch(
            source="jira",
            observed_at=t(9, 44),
            scope_fingerprint="fp-jira-24",
            sprint=records.sprint,
            issues=list(later.issues.values()),
        ),
    )
    assert derive_today(replay, acked, t(9, 46)).since == s2.since


def test_stride_22_scope_change_starts_new_baseline_and_first_run_label() -> None:
    records = demo_records()
    first = _state(records)
    assert first.since.state == "first_run" and first.since.label == "Tracking from 9:10 AM"
    assert first.since.count == 0
    local = LocalOverrides(checkpoints=initial_checkpoints(records, t(9, 10)))
    moved = apply_sync(
        records,
        SyncBatch(
            source="jira",
            observed_at=t(9, 20),
            scope_fingerprint="fp-jira-NEW",
            issues=[i.model_copy(update={"status": "done"}) for i in records.issues.values()],
            sprint=records.sprint,
        ),
    )
    s = derive_today(moved, local, t(9, 15))
    assert s.since.state == "valid"
    assert s.since.needs_rebaseline == ["jira:acct"] and s.since.count == 0
    assert any("scope changed" in w for w in s.since.coverage_warnings)
    assert not s.since.moved_forward
