"""Drafts by audience: filter the inputs first, then fill a deterministic template.

Each audience has an allow-list of fact kinds; everything else, including private notes and
the local resume note, is dropped before any text is generated, so a private phrase cannot
reach a draft, a model input or a log line. A draft is a local preview and never closes an
item. Every line cites the fact it came from; a line without a source is not produced.
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .models import Records, TodayState

log = logging.getLogger(__name__)

AUDIENCES: dict[str, dict[str, object]] = {
    "standup": {"label": "Standup", "kinds": ("decision", "blocker", "pr")},
    "one_on_one": {"label": "Private 1:1", "kinds": ("promise",)},
    "product_partner": {"label": "Product partner", "kinds": ("scope", "date_risk", "decision")},
    "personal_planning": {
        "label": "Personal planning",
        "kinds": ("promise", "decision", "pr"),
    },
    "leadership": {"label": "Leadership update", "kinds": ("outcome", "risk", "decision")},
}
# Kinds no audience may use. Listed so a new audience cannot opt in by accident.
NEVER = ("private_note", "resume_note")

FactKind = Literal[
    "decision", "blocker", "pr", "promise", "outcome", "scope", "date_risk", "risk",
    "private_note", "resume_note",
]  # fmt: skip


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Fact(_M):
    id: str
    kind: FactKind
    text: str
    person: str | None = None


class DraftPreview(_M):
    audience: str
    label: str
    inputs: list[Fact] = Field(default_factory=list)
    lines: list[str] = Field(default_factory=list)
    text: str
    sources: list[str] = Field(default_factory=list)
    local_only: bool = True
    closes_item: bool = False
    sample: bool = True


def build_facts(
    records: Records, state: TodayState, private_notes: list[str] | None = None
) -> list[Fact]:
    """Every fact the page knows, public or not, tagged by kind."""
    facts: list[Fact] = []
    if state.primary and state.primary.kind == "decision":
        facts.append(
            Fact(
                id=state.primary.id, kind="decision", text=f"Decision needed: {state.primary.title}"
            )
        )
    blocked = [i for i in records.issues.values() if i.status == "blocked"]
    for i in sorted(blocked, key=lambda i: i.key):
        facts.append(Fact(id=i.key, kind="blocker", text=f"{i.key} is blocked on rollout scope."))
    if blocked:
        keys = ", ".join(sorted(i.key for i in blocked))
        facts.append(
            Fact(id="scope", kind="scope", text=f"Rollout scope is undecided; it blocks {keys}.")
        )
        facts.append(
            Fact(
                id="date", kind="date_risk", text="The pilot date is uncertain until scope is set."
            )
        )
        facts.append(
            Fact(
                id="risk",
                kind="risk",
                text=f"Remaining risk: {len(blocked)} ticket(s) blocked on scope.",
            )
        )
    for row in state.team.pull_requests:
        facts.append(Fact(id=row.ref, kind="pr", text=f"{row.ref}: {row.label}"))
    for m in state.team.strip:
        facts.append(Fact(id=f"outcome:{m}", kind="outcome", text=m))
    for p in state.promises.confirmed:
        facts.append(
            Fact(
                id=p.action_id,
                kind="promise",
                text=f"{p.title} ({p.recipient or 'no recipient'})",
                person=p.recipient,
            )
        )
    if state.since.resume_note:
        facts.append(Fact(id="resume", kind="resume_note", text=state.since.resume_note))
    for n, note in enumerate(private_notes or []):
        facts.append(Fact(id=f"note{n}", kind="private_note", text=note))
    return facts


def filter_inputs(facts: list[Fact], audience: str, person: str | None = None) -> list[Fact]:
    """Keep only what ``audience`` may see; a 1:1 keeps only that person's promises."""
    if audience not in AUDIENCES:
        raise ValueError(f"unknown audience {audience!r}")
    allowed = set(AUDIENCES[audience]["kinds"]) - set(NEVER)  # type: ignore[arg-type]
    kept = [f for f in facts if f.kind in allowed]
    if audience == "one_on_one":
        kept = [f for f in kept if person is not None and f.person == person]
    return kept


def build_draft(
    records: Records,
    state: TodayState,
    audience: str,
    private_notes: list[str] | None,
    person: str | None = None,
) -> DraftPreview:
    """Filter first, then generate. Private notes are never read after ``build_facts``."""
    inputs = filter_inputs(build_facts(records, state, private_notes), audience, person)
    label = str(AUDIENCES[audience]["label"])
    lines = [f.text for f in inputs]
    body = "\n".join(f"- {x}" for x in lines) or "Nothing to include for this audience."
    # Counts only: the log must never carry fact text.
    log.info("draft built audience=%s inputs=%d", audience, len(inputs))
    return DraftPreview(
        audience=audience,
        label=label,
        inputs=inputs,
        lines=lines,
        text=f"{label} draft (sample)\n{body}",
        sources=[f.id for f in inputs],
    )
