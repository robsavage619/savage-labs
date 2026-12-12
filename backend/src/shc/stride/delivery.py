"""Delivery view: sprint issues and PRs with their links, built from records plus TodayState."""

from __future__ import annotations

from .models import Records, Sprint, TodayState, _Model

STATUS_ORDER = ("blocked", "review", "in_progress", "todo", "unknown", "done")


class DeliveryIssue(_Model):
    key: str
    project: str
    title: str
    status: str
    owner: str | None
    blocked_reason_key: str | None
    pr_refs: list[str]


class DeliveryPr(_Model):
    ref: str
    number: int
    issue_key: str | None
    title: str
    author: str | None
    state: str
    label: str
    wait_hours: int | None
    reviewers: list[str]
    reviewed: bool
    on_today: bool
    reason: str


class DeliveryView(_Model):
    sprint: Sprint | None
    scope_note: str
    issues: list[DeliveryIssue]
    prs: list[DeliveryPr]
    unlinked_pr_refs: list[str]
    projects: list[str]
    owners: list[str]
    reviewers: list[str]


def build_delivery(records: Records, state: TodayState) -> DeliveryView:
    """Join issues to PRs for the Delivery route. Pure; the Today totals' IDs resolve here."""
    rows = {r.ref: r for r in state.team.pull_requests}
    by_issue: dict[str, list[str]] = {}
    for pr in records.pull_requests.values():
        if pr.issue_key:
            by_issue.setdefault(pr.issue_key, []).append(pr.ref)
    issues = sorted(
        records.issues.values(),
        key=lambda i: (STATUS_ORDER.index(i.status), i.key),
    )
    prs = []
    for pr in sorted(records.pull_requests.values(), key=lambda p: p.ref):
        row = rows.get(pr.ref)
        if row is None:
            continue
        prs.append(
            DeliveryPr(
                ref=pr.ref,
                number=pr.number,
                issue_key=pr.issue_key,
                title=pr.title,
                author=pr.author,
                state=pr.state,
                label=row.label,
                wait_hours=row.wait_hours,
                reviewers=list(pr.requested_reviewers),
                reviewed=pr.first_human_review_at is not None,
                on_today=row.on_today,
                reason=row.reason,
            )
        )
    return DeliveryView(
        sprint=state.team.sprint,
        scope_note="No baseline yet; scope change since sprint start is unknown",
        issues=[
            DeliveryIssue(
                key=i.key,
                project=i.key.split("-")[0],
                title=i.title,
                status=i.status,
                owner=i.owner,
                blocked_reason_key=i.blocked_reason_key,
                pr_refs=by_issue.get(i.key, []),
            )
            for i in issues
        ],
        prs=prs,
        unlinked_pr_refs=[p.ref for p in prs if not p.issue_key],
        projects=sorted({i.key.split("-")[0] for i in issues}),
        owners=sorted({i.owner for i in issues if i.owner}),
        reviewers=sorted({r for p in prs for r in p.reviewers}),
    )
