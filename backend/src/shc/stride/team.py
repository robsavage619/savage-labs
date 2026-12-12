"""Team-flow totals. Each number carries its contributing IDs; unknown is not zero."""

from __future__ import annotations

from .models import Metric, PrRow, Records, TeamState
from .pr import PrVerdict

BLOCK_REASON_TEXT = {"scope": "on scope"}


def _unavailable(key: str, label: str) -> Metric:
    return Metric(
        key=key,
        value=None,
        denominator=None,
        state="unavailable",
        text=f"{label}: unavailable",
        contributing_ids=[],
        stale=True,
    )


def build_team(
    records: Records,
    verdicts: dict[str, PrVerdict],
    on_today: set[str],
    status: dict[str, str],
) -> TeamState:
    """Compute the four team measures and the Delivery PR rows.

    Args:
        records: Last complete snapshot.
        verdicts: PR ref to eligibility verdict.
        on_today: PR refs currently surfaced on Today.
        status: Worst health status per source.
    """
    jira, github = status.get("jira"), status.get("github")
    pr_rows = [
        PrRow(
            ref=pr.ref,
            issue_key=pr.issue_key,
            label=v.label,
            wait_hours=int(v.wait.total_seconds() // 3600) if v.wait is not None else None,
            on_today=pr.ref in on_today,
            reason=v.reason,
        )
        for pr in sorted(records.pull_requests.values(), key=lambda p: p.ref)
        if (v := verdicts.get(pr.ref))
    ]
    jira_ok = jira not in (None, "unconfigured", "unavailable")
    gh_ok = github not in (None, "unconfigured", "unavailable")
    metrics: list[Metric] = []
    sprint = records.sprint
    empty: str | None = None

    if sprint is None or not jira_ok:
        empty = "No sprint selected" if jira_ok else "Unavailable"
        metrics += [
            _unavailable("tickets_done", "Tickets"),
            _unavailable("tickets_blocked", "Blocked"),
        ]
    else:
        stale = jira != "fresh"
        issues = sorted(records.issues.values(), key=lambda i: i.key)
        done = [i.key for i in issues if i.status == "done"]
        blocked = [i for i in issues if i.status == "blocked"]
        unmapped = [i.key for i in issues if i.status == "unknown"]
        metrics.append(
            Metric(
                key="tickets_done",
                value=len(done),
                denominator=len(issues),
                state="known",
                text=f"{len(done)} / {len(issues)} tickets done",
                contributing_ids=done,
                unmapped_ids=unmapped,
                stale=stale,
            )
        )
        reasons = {i.blocked_reason_key for i in blocked}
        qualifier = None
        if len(reasons) == 1 and (only := next(iter(reasons))) in BLOCK_REASON_TEXT:
            qualifier = BLOCK_REASON_TEXT[only]
        metrics.append(
            Metric(
                key="tickets_blocked",
                value=len(blocked),
                denominator=len(issues),
                state="known",
                text=f"{len(blocked)} blocked" + (f" {qualifier}" if qualifier else ""),
                contributing_ids=[i.key for i in blocked],
                qualifier=qualifier,
                stale=stale,
            )
        )

    if not gh_ok:
        metrics += [
            _unavailable("prs_in_review", "PRs"),
            _unavailable("oldest_review_wait", "Review wait"),
        ]
    else:
        stale = github != "fresh"
        open_prs = sorted(
            (p for p in records.pull_requests.values() if p.state == "open"), key=lambda p: p.ref
        )
        n = len(open_prs)
        metrics.append(
            Metric(
                key="prs_in_review",
                value=n,
                denominator=None,
                state="known",
                text=f"{n} PR{'s' if n != 1 else ''} in review",
                contributing_ids=[p.ref for p in open_prs],
                stale=stale,
            )
        )
        waiting = [p for p in open_prs if p.first_human_review_at is None]
        known = [(verdicts[p.ref].wait, p.ref) for p in waiting if verdicts[p.ref].wait is not None]
        unknown_ids = [p.ref for p in waiting if verdicts[p.ref].wait is None]
        ids = [p.ref for p in waiting]
        if not waiting:
            m = Metric(
                key="oldest_review_wait",
                value=None,
                denominator=None,
                state="none",
                text="None waiting",
                contributing_ids=[],
                stale=stale,
            )
        elif known:
            hours = int(max(w.total_seconds() for w, _ in known if w is not None) // 3600)
            m = Metric(
                key="oldest_review_wait",
                value=hours,
                denominator=None,
                state="known",
                text=f"{hours}h oldest first review wait",
                contributing_ids=ids,
                qualifier="some ages unknown" if unknown_ids else None,
                unmapped_ids=unknown_ids,
                stale=stale,
            )
        else:
            m = Metric(
                key="oldest_review_wait",
                value=None,
                denominator=None,
                state="unknown",
                text="Wait unknown",
                contributing_ids=ids,
                unmapped_ids=unknown_ids,
                stale=stale,
            )
        metrics.append(m)

    return TeamState(
        sprint=sprint if jira_ok else None,
        empty_text=empty,
        metrics=metrics,
        strip=[m.text for m in metrics],
        pull_requests=pr_rows,
        stale=any(m.stale for m in metrics),
    )
