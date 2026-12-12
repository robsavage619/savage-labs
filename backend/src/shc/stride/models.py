"""Typed records and page state for STRIDE.

Input records follow BUILD.md section 4. Every instant is normalized to UTC on
validation; date-only values stay ``date``. Absence is ``None``, never zero.
``TodayState`` is the single output of ``derive_today``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


# --------------------------------------------------------------------------- inputs

Classification = Literal["direct", "fyi", "unclassified"]


class Evidence(_Model):
    """One observed source item (message, email, ticket or PR fact)."""

    source: str
    account: str
    external_id: str
    revision: int = 1
    thread_key: str | None = None
    author: str | None = None
    event_time: UtcDatetime | None = None
    deep_link: str | None = None
    excerpt: str | None = None
    related_ids: list[str] = Field(default_factory=list)
    last_verified: UtcDatetime
    classification: Classification = "direct"
    fyi_group: str | None = None

    @property
    def id(self) -> str:
        return f"{self.source}:{self.account}:{self.external_id}"


ActionKind = Literal["decision", "request", "pr_review", "follow_up", "promise", "capture"]
PrIntent = Literal["review", "coordinate"]


class DeadlineCandidate(_Model):
    evidence_id: str
    at: UtcDatetime


class Action(_Model):
    """One actionable situation. Provider-side fields only; local state lives in overrides."""

    id: str
    kind: ActionKind
    title: str
    impact: str | None = None
    suggestion: str | None = None
    owner: str = "rob"
    affected_person: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    created: UtcDatetime
    deadline: UtcDatetime | None = None
    deadline_date: date | None = None
    deadline_candidates: list[DeadlineCandidate] = Field(default_factory=list)
    related_meeting: str | None = None
    blocker_count: int | None = None
    status: Literal["open", "closed", "dismissed"] = "open"
    pr_ref: str | None = None
    pr_intent: PrIntent | None = None
    direct_request: bool = True
    withdrawn_reason: str | None = None
    for_date: date | None = None


PromiseState = Literal["proposed", "confirmed", "dismissed"]


class Promise(_Model):
    """Commitment attached to an Action (``action_id`` is its identity)."""

    action_id: str
    recipient: str | None = None
    supporting_words: str | None = None
    origin: Literal["outgoing_message", "manual"] = "manual"
    state: PromiseState = "proposed"
    follow_up_date: date | None = None
    completed_at: UtcDatetime | None = None
    evidence_id: str | None = None
    evidence_revision: int | None = None
    ambiguity: str | None = None


class Meeting(_Model):
    event_id: str
    occurrence_id: str
    start: UtcDatetime
    end: UtcDatetime
    response: Literal["accepted", "tentative", "declined", "none"] = "accepted"
    availability: Literal["busy", "free", "oof", "tentative"] = "busy"
    canceled: bool = False
    all_day: bool = False
    private: bool = False
    title: str | None = None
    linked_action_ids: list[str] = Field(default_factory=list)
    source: str = "outlook-calendar"
    account: str = "acct"


class SourceHealth(_Model):
    source: str
    account: str = "acct"
    enabled_scope: str | None = None
    scope_fingerprint: str = ""
    cursor: str | None = None
    last_attempt: UtcDatetime | None = None
    last_complete_success: UtcDatetime | None = None
    error_class: str | None = None
    partial: bool = False
    refresh_interval_minutes: int = 5
    snapshot_revision: str | None = None

    @property
    def key(self) -> str:
        return f"{self.source}:{self.account}"


IssueStatus = Literal["todo", "in_progress", "review", "blocked", "done", "unknown"]


class Issue(_Model):
    key: str
    title: str
    status: IssueStatus
    owner: str | None = None
    blocked_reason_key: str | None = None
    change_cause: str | None = None
    first_observed: UtcDatetime | None = None
    updated_at: UtcDatetime | None = None
    revision: int = 1
    source: str = "jira"
    account: str = "acct"


class PullRequest(_Model):
    repo: str
    number: int
    issue_key: str | None = None
    title: str = ""
    author: str | None = None
    state: Literal["open", "draft", "closed", "merged"] = "open"
    ready_at: UtcDatetime | None = None
    history_complete: bool = True
    requested_reviewers: list[str] = Field(default_factory=list)
    first_human_review_at: UtcDatetime | None = None
    changes_requested: bool = False
    author_responded: bool = False
    checks_failing: bool = False
    coverage_complete: bool = True
    updated_at: UtcDatetime | None = None
    revision: int = 1
    source: str = "github"
    account: str = "acct"

    @property
    def ref(self) -> str:
        return f"{self.repo}#{self.number}"


class Sprint(_Model):
    name: str
    day: int
    total_days: int
    goal: str | None = None


class Config(_Model):
    team: str = "Checkout"
    viewer: str = "rob"
    timezone: str = "America/Los_Angeles"
    pr_wait_threshold_hours: int = 24
    owns_review_rotation: bool = False
    required_sources: list[str] = Field(
        default_factory=lambda: ["jira", "github", "slack", "outlook-mail", "outlook-calendar"]
    )


class Records(_Model):
    """Normalized facts. Keyed so a repeated upsert is a no-op."""

    config: Config = Field(default_factory=Config)
    evidence: dict[str, Evidence] = Field(default_factory=dict)
    actions: dict[str, Action] = Field(default_factory=dict)
    promises: dict[str, Promise] = Field(default_factory=dict)
    meetings: dict[str, Meeting] = Field(default_factory=dict)
    issues: dict[str, Issue] = Field(default_factory=dict)
    pull_requests: dict[str, PullRequest] = Field(default_factory=dict)
    sprint: Sprint | None = None
    source_health: dict[str, SourceHealth] = Field(default_factory=dict)


# ------------------------------------------------------------------- local overrides


class ActionOverride(_Model):
    status: Literal["open", "closed", "dismissed", "deferred", "waiting"] = "open"
    wake_time: UtcDatetime | None = None
    waiting_on: str | None = None
    title: str | None = None
    deadline: UtcDatetime | None = None
    deadline_date: date | None = None


class PromiseDecision(_Model):
    state: Literal["confirmed", "dismissed"]
    evidence_revision: int | None = None
    completed_at: UtcDatetime | None = None


class LocalView(_Model):
    selected_id: str | None = None
    focus: bool = False
    pending_refresh: bool = False
    open_draft_for: str | None = None
    resume_note: str | None = None
    last_reversible_action: str | None = None


class ReviewCheckpoint(_Model):
    """Last acknowledged complete revision of one source scope.

    ``observed`` is the compact entity-to-state digest that revision showed; it is what
    "since you last checked" diffs against.
    """

    account: str
    source: str
    scope_fingerprint: str
    acknowledged_revision: str | None = None
    timestamp: UtcDatetime
    observed: dict[str, str] = Field(default_factory=dict)


class LocalOverrides(_Model):
    actions: dict[str, ActionOverride] = Field(default_factory=dict)
    promises: dict[str, PromiseDecision] = Field(default_factory=dict)
    view: LocalView = Field(default_factory=LocalView)
    checkpoints: list[ReviewCheckpoint] = Field(default_factory=list)
    woken_acked: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------------- outputs


class DeadlineOption(_Model):
    evidence_id: str | None
    at: UtcDatetime


class DeadlineView(_Model):
    kind: Literal["instant", "date", "none"]
    instant: UtcDatetime | None = None
    on_date: date | None = None
    label: str | None = None
    overdue: bool = False
    minutes_remaining: int | None = None
    time_risk: bool = False
    conflict: list[DeadlineOption] = Field(default_factory=list)


class ClaimView(_Model):
    evidence_id: str
    source: str
    actor: str | None
    at: UtcDatetime | None
    observed_only: bool
    excerpt: str | None
    deep_link: str | None
    stale: bool
    hidden: bool


class WhyThis(_Model):
    rank_reason: str
    claims: list[ClaimView]
    stale: bool


class ActionView(_Model):
    id: str
    kind: ActionKind
    kicker: str
    title: str
    impact: str | None
    suggestion: str | None
    affected_person: str | None
    deadline: DeadlineView
    band: int | None
    is_promise: bool
    blocker_count: int | None
    pr_ref: str | None
    pr_label: str | None
    wait_hours: int | None
    prep_meeting_ids: list[str]
    source_changed: str | None
    why: WhyThis


class SwitchOffer(_Model):
    action_id: str
    text: str


class PromiseRow(_Model):
    action_id: str
    recipient: str | None
    title: str
    deadline: DeadlineView
    follow_up_date: date | None
    is_primary: bool
    supporting_words: str | None
    origin: str
    completed_at: UtcDatetime | None


class SuggestionRow(_Model):
    action_id: str
    recipient: str | None
    title: str
    supporting_words: str | None
    deadline: DeadlineView
    ambiguity: str | None
    source: str | None
    evidence_id: str | None
    evidence_revision: int | None


class PromisesState(_Model):
    shown_limit: int
    confirmed: list[PromiseRow]
    completed: list[PromiseRow]
    suggestions: list[SuggestionRow]


class DeferredRow(_Model):
    action_id: str
    title: str
    wake_time: UtcDatetime | None
    wake_label: str | None
    waiting_on: str | None
    wake_after_deadline: bool


class FyiGroup(_Model):
    label: str
    count: int


class FyiState(_Model):
    count: int
    groups: list[FyiGroup]
    evidence_ids: list[str]


class AgendaMeeting(_Model):
    occurrence_id: str
    title: str
    start: UtcDatetime
    end: UtcDatetime
    minutes_until: int | None
    tentative: bool
    private: bool
    prep_action_ids: list[str]
    overlaps_with: list[str]


class AgendaState(_Model):
    state: Literal["in_meeting", "before_meeting", "no_more_meetings", "unavailable"]
    headline: str
    minutes_until_next: int | None
    current: list[AgendaMeeting]
    next_two: list[AgendaMeeting]
    busy_until: UtcDatetime | None
    open_after_minutes: int | None
    stale: bool
    free_time_suppressed: bool
    all_day: list[str]
    conflicts: list[tuple[str, str]]


class Metric(_Model):
    key: str
    value: int | None
    denominator: int | None
    state: Literal["known", "none", "unknown", "unavailable"]
    text: str
    contributing_ids: list[str]
    qualifier: str | None = None
    unmapped_ids: list[str] = Field(default_factory=list)
    stale: bool = False


class PrRow(_Model):
    ref: str
    issue_key: str | None
    label: str
    wait_hours: int | None
    on_today: bool
    reason: str


class TeamState(_Model):
    sprint: Sprint | None
    empty_text: str | None
    metrics: list[Metric]
    strip: list[str]
    pull_requests: list[PrRow]
    stale: bool


class SourceRow(_Model):
    source: str
    account: str | None
    status: Literal["fresh", "stale", "partial", "error", "revoked", "unconfigured", "unavailable"]
    last_complete_success: UtcDatetime | None
    last_attempt: UtcDatetime | None
    minutes_since_success: int | None
    warning: str | None


class SourcesState(_Model):
    rows: list[SourceRow]
    all_current: bool
    line: str


class SinceChange(_Model):
    heading: Literal["need_decision", "moved_forward"]
    text: str
    entity_ids: list[str]


class WaitingItem(_Model):
    entity_id: str
    text: str


class SinceState(_Model):
    state: Literal["none", "first_run", "valid", "scope_changed", "incomplete"]
    label: str
    count: int
    resume_note: str | None
    preview: list[SinceChange]
    need_decision: list[SinceChange]
    moved_forward: list[SinceChange]
    still_waiting: list[WaitingItem]
    coverage_warnings: list[str]
    displayed_facts: dict[str, dict[str, str]]
    displayed_revisions: dict[str, str]
    needs_rebaseline: list[str]


class TodayState(_Model):
    as_of: UtcDatetime
    timezone: str
    local_date: date
    revision: str
    team_name: str
    primary: ActionView | None
    secondary: list[ActionView]
    more: list[ActionView]
    remaining_count: int
    more_count: int
    switch_offer: SwitchOffer | None
    woken: list[str]
    empty_state: Literal["open", "clear", "unverified"]
    empty_text: str | None
    agenda: AgendaState
    promises: PromisesState
    deferred: list[DeferredRow]
    fyi: FyiState
    needs_review_count: int
    team: TeamState
    sources: SourcesState
    since: SinceState
    selected_id: str | None
