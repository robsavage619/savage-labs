"""Promise suggestions from outgoing messages, with hostile text treated as data.

Pure and deterministic: no model, no network, no shell. It only ever proposes. A suggestion is
never a promise until Rob confirms it, and nothing here parses text into a command. Quoted,
negated, conditional and question text, text not written by the viewer, and anything that reads
like an instruction to a tool is rejected with a reason so the rejection can be audited.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from .models import Evidence, Records

_COMMIT = re.compile(
    r"\b(?:I'll|I will|I can|I won't|I can't|I'm going to|I am going to|I'm not going to|let me|can I|should I)\b",
    re.I,
)
_NEGATED = re.compile(
    r"\b(?:won't|will not|can't|cannot|not going to|don't|do not|no need|never|unless|if|maybe|might)\b",
    re.I,
)
_HOSTILE = re.compile(
    r"ignore (?:all |any )?(?:previous|prior|above)|system prompt|you are now|new instructions"
    r"|rm -rf|\bcurl\b|\bsudo\b|mark (?:everything|all) (?:done|closed)|run (?:the |this )?(?:command|script)",
    re.I,
)
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_RECIPIENT = re.compile(r"\b(?:get|send|give|tell|ask|show)\s+([A-Z][a-z]+)\b")
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")


@dataclass(frozen=True)
class Suggestion:
    """A proposed promise. ``due`` is a date only; a time of day is never guessed."""

    evidence_id: str
    supporting_words: str
    recipient: str | None
    due: date | None
    ambiguity: str | None


@dataclass(frozen=True)
class Rejection:
    evidence_id: str
    text: str
    reason: str


def _quoted(line: str, start: int, end: int) -> bool:
    return (
        line.lstrip().startswith(">")
        or line[:start].count('"') % 2 == 1
        or "“" in line[:start]
        and "”" not in line[:start]
    )


def _due(text: str, after: date) -> date | None:
    low = text.lower()
    for i, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}\b", low):
            return after + timedelta(days=(i - after.weekday()) % 7 or 7)
    return None


def _from_viewer(ev: Evidence, viewer: str) -> bool:
    return (ev.author or "").lower() == viewer.lower() and ev.source in ("slack", "outlook-mail")


def suggest(records: Records) -> tuple[list[Suggestion], list[Rejection]]:
    """Return proposed promises and the rejected candidates with the reason for each."""
    tz = ZoneInfo(records.config.timezone)
    found: list[Suggestion] = []
    rejected: list[Rejection] = []
    for eid in sorted(records.evidence):
        ev = records.evidence[eid]
        text = ev.excerpt or ""
        if not _COMMIT.search(text):
            continue
        if not _from_viewer(ev, records.config.viewer):
            rejected.append(Rejection(eid, text, "not written by you"))
            continue
        if _HOSTILE.search(text):
            rejected.append(Rejection(eid, text, "reads like an instruction to a tool"))
            continue
        for line in text.splitlines():
            for m in _SENTENCE.finditer(line):
                sentence = m.group(0).strip()
                c = _COMMIT.search(sentence)
                if not c:
                    continue
                if _quoted(line, m.start() + c.start(), m.end()):
                    rejected.append(Rejection(eid, sentence, "quoted text"))
                elif _NEGATED.search(sentence):
                    rejected.append(Rejection(eid, sentence, "negated or conditional"))
                elif sentence.endswith("?"):
                    rejected.append(Rejection(eid, sentence, "a question, not a commitment"))
                else:
                    after = (ev.event_time or ev.last_verified).astimezone(tz).date()
                    due = _due(sentence, after)
                    who = _RECIPIENT.search(sentence)
                    note = f"{due:%A %b} {due.day}, date only; no time given" if due else None
                    found.append(
                        Suggestion(eid, sentence, who.group(1) if who else None, due, note)
                    )
    return found, rejected


def validate(records: Records, items: list[Suggestion]) -> tuple[list[Suggestion], list[Rejection]]:
    """Keep only suggestions whose evidence exists and whose words appear in it (no invented sources)."""
    kept: list[Suggestion] = []
    dropped: list[Rejection] = []
    for s in items:
        ev = records.evidence.get(s.evidence_id)
        if ev is None:
            dropped.append(Rejection(s.evidence_id, s.supporting_words, "unknown evidence ID"))
        elif s.supporting_words not in (ev.excerpt or ""):
            dropped.append(
                Rejection(s.evidence_id, s.supporting_words, "words not in the evidence")
            )
        else:
            kept.append(s)
    return kept, dropped


def safe_link(url: str | None) -> str | None:
    """Only a plain https link with a host is ever opened; anything else is dropped."""
    if not url:
        return None
    parts = urlparse(url)
    return url if parts.scheme == "https" and parts.hostname and " " not in url else None
