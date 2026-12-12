"""Idempotent upsert of source snapshots into ``Records``.

Pure: no database, no network. Only a complete snapshot touches facts; an incomplete one
only records the attempt, so a failed or partial read can never manufacture a closure or
a false zero. Local completion and snoozes live in ``LocalOverrides`` and are never reset.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import Field

from .models import (
    Action,
    Evidence,
    Issue,
    Meeting,
    Promise,
    PullRequest,
    Records,
    SourceHealth,
    Sprint,
    UtcDatetime,
    _Model,
)


class SyncBatch(_Model):
    """One source read. ``complete`` is true only when every page was followed."""

    source: str
    account: str = "acct"
    observed_at: UtcDatetime
    complete: bool = True
    scope_fingerprint: str | None = None
    error_class: str | None = None
    refresh_interval_minutes: int | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    actions: list[Action] = Field(default_factory=list)
    promises: list[Promise] = Field(default_factory=list)
    meetings: list[Meeting] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
    pull_requests: list[PullRequest] = Field(default_factory=list)
    sprint: Sprint | None = None


def _digest(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def content_revision(records: Records) -> str:
    """Hash of the facts only; health timestamps do not move it."""
    return _digest(records.model_dump(mode="json", exclude={"source_health"}))


def _reconcile(
    old: dict[str, Any], incoming: dict[str, Any], source: str, account: str
) -> dict[str, Any]:
    """Replace one source scope with a complete snapshot.

    Entities of the scope that the snapshot omits are dropped (deletion reconciled). A stored
    copy with a newer revision beats an older incoming one, so a stale replay cannot regress.
    """
    out = {k: v for k, v in old.items() if not (v.source == source and v.account == account)}
    for key, item in incoming.items():
        have = old.get(key)
        keep = have is not None and getattr(have, "revision", 0) > getattr(item, "revision", 0)
        out[key] = have if keep else item
    return out


def _source_digest(records: Records, source: str, account: str) -> str:
    parts = {
        name: sorted(
            (
                v.model_dump(mode="json")
                for v in getattr(records, name).values()
                if v.source == source and v.account == account
            ),
            key=lambda d: json.dumps(d, sort_keys=True),
        )
        for name in ("evidence", "issues", "pull_requests", "meetings")
    }
    return _digest(parts)


def apply_sync(records: Records, batch: SyncBatch) -> Records:
    """Return ``records`` updated with one source read; replaying the batch changes nothing.

    Args:
        records: Current normalized facts and health.
        batch: The read to apply.

    Returns:
        New records. For an incomplete or failed batch only source health changes.
    """
    key = f"{batch.source}:{batch.account}"
    prior = records.source_health.get(key) or SourceHealth(
        source=batch.source, account=batch.account
    )
    interval = batch.refresh_interval_minutes or prior.refresh_interval_minutes
    health = dict(records.source_health)

    if not batch.complete or batch.error_class:
        health[key] = prior.model_copy(
            update={
                "last_attempt": batch.observed_at,
                "partial": not batch.complete,
                "error_class": batch.error_class,
                "refresh_interval_minutes": interval,
            }
        )
        return records.model_copy(update={"source_health": health})

    src, acct = batch.source, batch.account
    new = records.model_copy(
        update={
            "evidence": _reconcile(records.evidence, {e.id: e for e in batch.evidence}, src, acct),
            "issues": _reconcile(records.issues, {i.key: i for i in batch.issues}, src, acct),
            "pull_requests": _reconcile(
                records.pull_requests, {p.ref: p for p in batch.pull_requests}, src, acct
            ),
            "meetings": _reconcile(
                records.meetings, {m.occurrence_id: m for m in batch.meetings}, src, acct
            ),
            "actions": {**records.actions, **{a.id: a for a in batch.actions}},
            "promises": {**records.promises, **{p.action_id: p for p in batch.promises}},
            "sprint": batch.sprint if src == "jira" else records.sprint,
        }
    )
    health[key] = prior.model_copy(
        update={
            "last_attempt": batch.observed_at,
            "last_complete_success": batch.observed_at,
            "partial": False,
            "error_class": None,
            "scope_fingerprint": batch.scope_fingerprint or prior.scope_fingerprint,
            "refresh_interval_minutes": interval,
            "snapshot_revision": _source_digest(new, src, acct),
        }
    )
    return new.model_copy(update={"source_health": health})
