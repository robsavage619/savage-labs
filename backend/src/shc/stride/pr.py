"""PR eligibility for Today (BUILD.md section 4 table).

Every PR stays in Delivery; this only decides whether one may enter Today and what label
Delivery shows. Missing history means an unknown wait, never zero.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from .models import Config, PrIntent, PullRequest


@dataclass(frozen=True)
class PrVerdict:
    label: str
    eligible: bool
    reason: str
    wait: timedelta | None
    unreviewed: bool
    wait_met: bool


def evaluate_pr(
    pr: PullRequest,
    now: datetime,
    cfg: Config,
    *,
    direct_request: bool,
    intent: PrIntent | None,
) -> PrVerdict:
    """Apply the eligibility table to one PR.

    Args:
        pr: The pull request facts.
        now: Current instant.
        cfg: Viewer, rotation ownership and wait threshold.
        direct_request: A verified direct ask to the viewer exists on this PR.
        intent: ``coordinate`` for "help find a reviewer", ``review`` for "please review".

    Returns:
        Delivery label, whether it may enter Today, and the reason in words.
    """
    threshold = timedelta(hours=cfg.pr_wait_threshold_hours)
    reviewed = pr.first_human_review_at is not None
    wait: timedelta | None = None
    if not reviewed and pr.ready_at is not None and pr.history_complete:
        wait = now - pr.ready_at

    def verdict(label: str, eligible: bool, reason: str) -> PrVerdict:
        met = wait is not None and wait >= threshold
        return PrVerdict(label, eligible, reason, wait, not reviewed and pr.state == "open", met)

    if pr.state in ("draft", "closed", "merged"):
        return verdict("Draft" if pr.state == "draft" else "Closed", False, "No review reminder")
    if not pr.coverage_complete:
        return verdict("Review status unknown", False, "Coverage incomplete; nothing inferred")
    if not reviewed:
        if not pr.requested_reviewers:
            if direct_request or cfg.owns_review_rotation:
                why = "Verified request for your help" if direct_request else "You own the rotation"
                return verdict("Needs a reviewer", True, why)
            return verdict("Needs a reviewer", False, "No request to you and no rotation")
        direct = direct_request and intent != "coordinate"
        if direct:
            return verdict("Awaiting review", True, "Direct review request")
        if cfg.viewer in pr.requested_reviewers and wait is not None and wait >= threshold:
            return verdict("Awaiting review", True, "You are the requested reviewer past threshold")
        return verdict("Awaiting review", False, "A reviewer is already requested")
    if pr.changes_requested and not pr.author_responded:
        return verdict("Waiting on author", direct_request, "Changes requested; author silent")
    if pr.checks_failing:
        return verdict("Checks failing", direct_request, "Review delivered; checks failing")
    return verdict("In review", False, "Review delivered")
