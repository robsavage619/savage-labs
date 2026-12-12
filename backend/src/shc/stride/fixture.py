"""The exact demo fixture (BUILD.md section 3). Fictional names, work and numbers only.

Built as sync batches so tests exercise the same ``apply_sync`` path live data will use.
"""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from .models import (
    Action,
    Config,
    DeadlineCandidate,
    Evidence,
    Issue,
    LocalOverrides,
    Meeting,
    Promise,
    PullRequest,
    Records,
    Sprint,
)
from .store import SyncBatch, apply_sync

TZ = ZoneInfo("America/Los_Angeles")
ACCT = "acct"
REPO = "checkout-web"
PR218 = f"{REPO}#218"


def demo_now() -> datetime:
    """The frozen fixture clock: 2026-12-15 09:12 America/Los_Angeles."""
    return datetime(2026, 12, 15, 9, 12, tzinfo=TZ)


def t(hour: int, minute: int = 0, day: int = 15) -> datetime:
    """A fixture-local instant on 2026-12-``day``."""
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def _ev(
    source: str, ext: str, author: str | None, at: datetime, text: str | None, **kw
) -> Evidence:
    return Evidence(
        source=source,
        account=ACCT,
        external_id=ext,
        author=author,
        event_time=at,
        deep_link=f"https://example.invalid/{source}/{ext}",
        excerpt=text,
        last_verified=t(9, 10),
        **kw,
    )


def _jira_batch() -> SyncBatch:
    owners = ["Sam", "Priya", "Maya", "Jo", "Lee"]
    issues = [
        Issue(
            key=f"PAY-{n}",
            title=f"Retry task {n}",
            status="done",
            owner=owners[n % 5],
            first_observed=t(9, 10, 14),
        )
        for n in range(61, 70)
    ]
    issues += [
        Issue(
            key=k,
            title=f"Pilot-size blocker {k}",
            status="blocked",
            owner="Maya",
            blocked_reason_key="scope",
            change_cause="slack:acct:A-maya",
            first_observed=t(9, 10, 14),
        )
        for k in ("PAY-81", "PAY-84")
    ]
    issues += [
        Issue(
            key="PAY-74",
            title="Retry budget",
            status="review",
            owner="Jo",
            first_observed=t(9, 10, 14),
        ),
        Issue(
            key="PAY-75",
            title="Idempotency keys",
            status="review",
            owner="Sam",
            first_observed=t(9, 10, 14),
        ),
        Issue(
            key="PAY-76",
            title="Backoff jitter",
            status="review",
            owner="Priya",
            first_observed=t(9, 10, 14),
        ),
        Issue(
            key="PAY-88",
            title="Retry dashboard",
            status="in_progress",
            owner="Lee",
            first_observed=t(9, 10, 14),
        ),
        Issue(
            key="PAY-89",
            title="Retry alerts",
            status="in_progress",
            owner="Lee",
            first_observed=t(9, 10, 14),
        ),
    ]
    jira_ev = [
        _ev("jira", k, "Maya", t(7, 55), "Blocked on rollout scope", related_ids=[k])
        for k in ("PAY-81", "PAY-84")
    ]
    return SyncBatch(
        source="jira",
        observed_at=t(9, 10),
        scope_fingerprint="fp-jira-24",
        issues=issues,
        evidence=jira_ev,
        sprint=Sprint(
            name="Sprint 24", day=7, total_days=10, goal="Validate checkout retries by Friday"
        ),
    )


def _github_batch() -> SyncBatch:
    prs = [
        PullRequest(
            repo=REPO,
            number=218,
            issue_key="PAY-74",
            title="Retry budget",
            author="Jo",
            ready_at=t(7, 12, 14),
        ),
        PullRequest(
            repo=REPO,
            number=219,
            issue_key="PAY-75",
            title="Idempotency keys",
            author="Sam",
            ready_at=t(10, 0, 14),
            first_human_review_at=t(15, 0, 14),
            requested_reviewers=["Priya"],
        ),
        PullRequest(
            repo=REPO,
            number=220,
            issue_key="PAY-76",
            title="Backoff jitter",
            author="Priya",
            ready_at=t(11, 0, 14),
            first_human_review_at=t(16, 0, 14),
            requested_reviewers=["Sam"],
        ),
    ]
    ev = _ev(
        "github",
        "pr-218",
        "Jo",
        t(7, 12, 14),
        "PR #218 ready for review; no human review",
        related_ids=["PAY-74", PR218],
    )
    return SyncBatch(
        source="github",
        observed_at=t(9, 10),
        scope_fingerprint="fp-gh-1",
        pull_requests=prs,
        evidence=[ev],
    )


def _slack_batch() -> SyncBatch:
    ev = [
        _ev(
            "slack",
            "A-maya",
            "Maya",
            t(8, 12),
            "Can we hold at 5% for QA?",
            thread_key="decision:rollout-5pct",
            related_ids=["PAY-81", "PAY-84"],
        ),
        _ev(
            "slack",
            "B-jo",
            "Jo",
            t(7, 20, 14),
            "Can you help me find a reviewer for PAY-74?",
            related_ids=["PAY-74", PR218],
        ),
        _ev(
            "slack",
            "S1-out",
            "Rob",
            t(8, 50),
            "I'll get Lee a staging slot by Thursday.",
            related_ids=[],
        ),
    ]
    builds = [
        _ev(
            "slack",
            f"build-{n}",
            "ci-bot",
            t(8, n),
            f"Build {n} finished",
            classification="fyi",
            fyi_group="Build notifications",
        )
        for n in range(12)
    ]
    actions = [
        Action(
            id="A",
            kind="decision",
            title="Set the checkout pilot size",
            impact="Maya needs your call on a 5% pilot. Two tickets are blocked, and QA locks the "
            "test plan at 10.",
            affected_person="Maya",
            created=t(8, 12),
            deadline=t(10, 0),
            blocker_count=2,
            evidence_ids=[
                "slack:acct:A-maya",
                "outlook-mail:acct:A-qa",
                "jira:acct:PAY-81",
                "jira:acct:PAY-84",
            ],
            deadline_candidates=[
                DeadlineCandidate(evidence_id="outlook-mail:acct:A-qa", at=t(10, 0))
            ],
        ),
        Action(
            id="B",
            kind="pr_review",
            title="Find a reviewer for Jo",
            suggestion="Raise it at standup",
            affected_person="Jo",
            created=t(7, 20, 14),
            pr_ref=PR218,
            pr_intent="coordinate",
            evidence_ids=["slack:acct:B-jo", "github:acct:pr-218"],
        ),
        Action(
            id="P1",
            kind="promise",
            title="Find Friday coverage for Jo",
            affected_person="Jo",
            created=t(17, 0, 14),
            deadline=t(10, 30),
        ),
        Action(
            id="P2",
            kind="promise",
            title="Share the demo recording",
            affected_person="Lee",
            created=t(17, 5, 14),
            deadline=t(15, 0),
        ),
        Action(
            id="S1",
            kind="promise",
            title="Get Lee a staging slot",
            affected_person="Lee",
            created=t(8, 50),
            deadline_date=date(2026, 12, 17),
            evidence_ids=["slack:acct:S1-out"],
        ),
    ]
    promises = [
        Promise(action_id="P1", recipient="Jo", state="confirmed", origin="manual"),
        Promise(action_id="P2", recipient="Lee", state="confirmed", origin="manual"),
        Promise(
            action_id="S1",
            recipient="Lee",
            state="proposed",
            origin="outgoing_message",
            supporting_words="I'll get Lee a staging slot by Thursday.",
            evidence_id="slack:acct:S1-out",
            evidence_revision=1,
            ambiguity="Thursday Dec 17, date only; no time given",
        ),
    ]
    return SyncBatch(
        source="slack",
        observed_at=t(9, 10),
        scope_fingerprint="fp-slack-1",
        evidence=ev + builds,
        actions=actions,
        promises=promises,
    )


def _mail_batch() -> SyncBatch:
    ev = [
        _ev(
            "outlook-mail",
            "A-qa",
            "QA lead",
            t(8, 30),
            "We lock the test plan at 10.",
            thread_key="decision:rollout-5pct",
            related_ids=["PAY-81", "PAY-84"],
        ),
        _ev(
            "outlook-mail",
            "C-fin",
            "Finance",
            t(8, 40),
            "Can you confirm next sprint's capacity by 4 today?",
        ),
    ]
    ev += [
        _ev(
            "outlook-mail",
            f"news-{n}",
            "Newsletter",
            t(7, n),
            f"Newsletter {n}",
            classification="fyi",
            fyi_group="Newsletters",
        )
        for n in range(4)
    ]
    action = Action(
        id="C",
        kind="request",
        title="Confirm the capacity estimate",
        impact="Finance needs next sprint's capacity confirmed by 4 PM today.",
        affected_person="Finance",
        created=t(8, 40),
        deadline=t(16, 0),
        evidence_ids=["outlook-mail:acct:C-fin"],
    )
    return SyncBatch(
        source="outlook-mail",
        observed_at=t(9, 10),
        scope_fingerprint="fp-mail-1",
        evidence=ev,
        actions=[action],
    )


def _calendar_batch() -> SyncBatch:
    meetings = [
        Meeting(
            event_id="E1",
            occurrence_id="E1@2026-12-15",
            start=t(9, 30),
            end=t(9, 45),
            title="standup",
            linked_action_ids=["A", "B"],
        ),
        Meeting(
            event_id="E2",
            occurrence_id="E2@2026-12-15",
            start=t(10, 30),
            end=t(11, 0),
            title="1:1 with Jo",
            linked_action_ids=["P1"],
        ),
    ]
    return SyncBatch(
        source="outlook-calendar",
        observed_at=t(9, 10),
        scope_fingerprint="fp-cal-1",
        meetings=meetings,
    )


def demo_batches() -> list[SyncBatch]:
    return [_jira_batch(), _github_batch(), _slack_batch(), _mail_batch(), _calendar_batch()]


def demo_records() -> Records:
    """Load the fixture through ``apply_sync`` into empty records."""
    records = Records(config=Config())
    for batch in demo_batches():
        records = apply_sync(records, batch)
    return records


def demo_local() -> LocalOverrides:
    return LocalOverrides()
