"""Local work for the STRIDE sample: capture, defer, done, waiting, drafts, focus, review, undo.

Every write is one store transaction and is on disk before the call returns. Each undoable
write leaves one undo slot holding the previous body of the records it touched; undo restores
those records by ID and nothing else. Drafts, selection and focus never take the slot. A stale
``expected_revision`` is rejected with the stored copy and the caller's attempted values.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Callable
from datetime import datetime
from typing import Any

from .derive import derive_today
from .fixture import demo_now, demo_records
from .localstore import Conflict, Doc, LocalStore, Txn
from .models import (
    Action,
    ActionOverride,
    LocalOverrides,
    LocalView,
    Promise,
    PromiseDecision,
    Records,
    ReviewCheckpoint,
    TodayState,
)
from .recovery import recovery_block
from .scenarios import SCENARIOS, apply_scenario
from .since import acknowledge, initial_checkpoints

ACTION, PROMISE, CAPTURE, DRAFT, VIEW = "action", "promise", "capture", "draft", "view"
CHECK, ACKED, DISMISSAL, SCENARIO = "checkpoints", "acked", "dismissal", "scenario"
MAX_CAPTURE, MAX_DRAFT, MAX_NOTE = 2000, 4000, 200
KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
REASONS = {"wrong_owner", "already_handled", "duplicate", "incorrect_deadline"}
ACTION_OPS = {"done", "reopen", "defer", "bring_back", "wait", "acknowledge_wake"}
PROMISE_OPS = {"confirm", "dismiss", "complete", "reopen"}


class LocalError(Exception):
    """A request the service refuses. ``extra`` carries the caller's attempted values back."""

    def __init__(
        self, status: int, code: str, message: str, extra: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.extra = status, code, message, extra or {}


def conflict_error(exc: Conflict, attempted: dict[str, Any]) -> LocalError:
    """Turn a stale-revision failure into a 409 that keeps what the user was trying to save."""
    return LocalError(
        409,
        "conflict",
        "This changed somewhere else. Your edit was not applied.",
        {"current_revision": exc.current.rev, "current": exc.current.body, "attempted": attempted},
    )


def _dump(model: Any) -> dict[str, Any]:
    return model.model_dump(mode="json")


class LocalService:
    """Reads and writes STRIDE's local work against the sample records."""

    def __init__(
        self,
        store: LocalStore,
        records_fn: Callable[[], Records] = demo_records,
        now_fn: Callable[[], datetime] = demo_now,
    ) -> None:
        self.store, self.records_fn, self.now_fn = store, records_fn, now_fn

    # ------------------------------------------------------------------ assembling

    def _records(self, t: Txn) -> Records:
        records = self.records_fn()
        actions, promises = dict(records.actions), dict(records.promises)
        for cid, doc in t.all(CAPTURE).items():
            body = doc.body or {}
            actions[cid] = Action(
                id=cid, kind="promise", title=body["text"], created=body["created"]
            )
            promises[cid] = Promise(action_id=cid, origin="manual", state="confirmed")
        return records.model_copy(update={"actions": actions, "promises": promises})

    def _overrides(self, t: Txn, undo_label: str | None) -> LocalOverrides:
        checks = (t.get(CHECK, "all").body or {}).get("items", [])
        view = {**(t.get(VIEW, "view").body or {}), "last_reversible_action": undo_label}
        return LocalOverrides(
            actions={i: ActionOverride(**d.body or {}) for i, d in t.all(ACTION).items()},
            promises={i: PromiseDecision(**d.body or {}) for i, d in t.all(PROMISE).items()},
            view=LocalView(**view),
            checkpoints=[ReviewCheckpoint(**c) for c in checks],
            woken_acked=list((t.get(ACKED, "all").body or {}).get("ids", [])),
        )

    def _world(self, t: Txn) -> tuple[Records, LocalOverrides, datetime, dict[str, Any] | None]:
        undo = t.meta_get("undo")
        name = (t.get(SCENARIO, "demo").body or {}).get("name")
        records, now = apply_scenario(name, self._records(t), self.now_fn())
        return records, self._overrides(t, undo["label"] if undo else None), now, undo

    def view_of(self, t: Txn) -> tuple[Records, LocalOverrides, TodayState, dict[str, Any]]:
        """Derive the page and the client-side local snapshot inside ``t``."""
        records, local, now, undo = self._world(t)
        state = derive_today(records, local, now)
        view = t.get(VIEW, "view")
        revs = {
            "actions": t.revs(ACTION),
            "promises": t.revs(PROMISE),
            "drafts": t.revs(DRAFT),
            "view": view.rev,
        }
        snap = {
            "revision": int(t.meta_get("seq") or 0),
            "revisions": revs,
            "drafts": {i: d.body["text"] for i, d in t.all(DRAFT).items() if d.body},
            "view": {
                "selected_id": local.view.selected_id,
                "focus": local.view.focus,
                "resume_note": local.view.resume_note,
                "open_draft_for": local.view.open_draft_for,
            },
            "undo": {"id": undo["id"], "label": undo["label"]} if undo else None,
            "scenario": (t.get(SCENARIO, "demo").body or {}).get("name"),
            "dismissals": {i: d.body for i, d in t.all(DISMISSAL).items() if d.body},
            "captures": [
                {"id": i, "text": (d.body or {})["text"], "revision": d.rev}
                for i, d in sorted(t.all(CAPTURE).items())
            ],
        }
        return records, local, state, snap

    def snapshot(self) -> dict[str, Any]:
        """Current page state plus the local snapshot (revisions the client must echo back)."""
        with self.store.read() as t:
            _, _, state, snap = self.view_of(t)
        return {
            "state": _dump(state),
            "local": snap,
            "recovery": recovery_block(state, snap["scenario"]),
        }

    def delivery_inputs(self) -> tuple[Records, TodayState]:
        with self.store.read() as t:
            records, _, state, _ = self.view_of(t)
        return records, state

    # -------------------------------------------------------------------- writing

    def _commit(
        self, t: Txn, label: str, edits: list[tuple[str, str, dict[str, Any] | None, int | None]]
    ) -> None:
        changes = []
        for kind, ident, body, expected in edits:
            prev = t.get(kind, ident)
            new = t.put(kind, ident, body, expected)
            changes.append({"kind": kind, "id": ident, "prev": prev.body, "rev_after": new.rev})
        t.meta_put("undo", {"id": uuid.uuid4().hex[:12], "label": label, "changes": changes})
        t.bump()

    def _done(self, replayed: bool = False, notice: str | None = None) -> dict[str, Any]:
        return {**self.snapshot(), "replayed": replayed, "notice": notice}

    def capture(self, text: str, key: str) -> dict[str, Any]:
        """Save a plain-text capture as one manual promise with no deadline guessed."""
        clean = text.strip()
        if not clean:
            raise LocalError(422, "empty", "Nothing to save.", {"attempted": {"text": text}})
        if len(clean) > MAX_CAPTURE:
            raise LocalError(422, "too_long", "That is too long.", {"attempted": {"text": text}})
        if not KEY_RE.match(key):
            raise LocalError(422, "bad_key", "Idempotency key must be 8 to 80 safe characters.")
        with self.store.txn() as t:
            if (existing := t.idem_get(key)) is not None:
                return {**self._peek(existing), "replayed": True, "notice": "Already saved"}
            cid = "cap-" + hashlib.sha1(key.encode()).hexdigest()[:10]
            body = {"text": clean, "created": self.now_fn().isoformat()}
            self._commit(t, "Captured", [(CAPTURE, cid, body, 0)])
            t.idem_put(key, cid)
        return {**self._done(notice="Captured locally · no deadline guessed"), "record_id": cid}

    def _peek(self, cid: str) -> dict[str, Any]:
        return {**self.snapshot(), "record_id": cid}

    def patch_action(
        self, ident: str, expected: int, op: str, body: dict[str, Any]
    ) -> dict[str, Any]:
        """Apply Done, reopen, defer, bring back, wait or acknowledge to one action."""
        attempted = {"op": op, **body}
        if op not in ACTION_OPS:
            raise LocalError(422, "bad_op", f"Unknown change: {op}")
        with self.store.txn() as t:
            records, _, now, _ = self._world(t)
            if ident not in records.actions:
                raise LocalError(404, "not_found", "No such item.")
            if op == "acknowledge_wake":
                ids = list((t.get(ACKED, "all").body or {}).get("ids", []))
                if ident in ids:
                    return {**self.snapshot(), "replayed": True, "notice": None}
                t.put(ACKED, "all", {"ids": [*ids, ident]})
                t.bump()
                notice = None
            else:
                cur = t.get(ACTION, ident)
                new, notice = self._action_body(op, body, now, attempted)
                if (cur.body or {"status": "open"}) == new:
                    return {**self.snapshot(), "replayed": True, "notice": None}
                try:
                    self._commit(t, notice, [(ACTION, ident, new, expected)])
                except Conflict as exc:
                    raise conflict_error(exc, attempted) from exc
        return self._done(notice=notice)

    @staticmethod
    def _action_body(
        op: str, body: dict[str, Any], now: datetime, attempted: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        def when() -> datetime:
            raw = body.get("wake_time")
            try:
                at = datetime.fromisoformat(str(raw))
            except ValueError:
                raise LocalError(
                    422, "bad_time", "Pick a valid time.", {"attempted": attempted}
                ) from None
            if at.tzinfo is None:
                raise LocalError(
                    422, "bad_time", "That time needs a zone.", {"attempted": attempted}
                )
            if at <= now:
                raise LocalError(
                    422, "past_time", "Pick a time in the future.", {"attempted": attempted}
                )
            return at

        if op == "done":
            return {"status": "closed"}, "Closed locally · Sources unchanged"
        if op in ("reopen", "bring_back"):
            return {"status": "open"}, "Brought back" if op == "bring_back" else "Reopened locally"
        if op == "defer":
            at = when()
            return {"status": "deferred", "wake_time": at.isoformat()}, "Deferred"
        who = str(body.get("waiting_on") or "").strip()
        if not who:
            raise LocalError(
                422, "needs_person", "Say who you are waiting on.", {"attempted": attempted}
            )
        at = when()
        return (
            {"status": "waiting", "waiting_on": who[:80], "wake_time": at.isoformat()},
            "Waiting on " + who[:80],
        )

    def patch_promise(
        self, ident: str, expected: int, op: str, reason: str | None = None
    ) -> dict[str, Any]:
        """Confirm, dismiss, complete or reopen a promise; replays are no-ops."""
        attempted = {"op": op, "reason": reason}
        if op not in PROMISE_OPS:
            raise LocalError(422, "bad_op", f"Unknown change: {op}")
        if reason is not None and reason not in REASONS:
            raise LocalError(422, "bad_reason", "Unknown dismissal reason.")
        with self.store.txn() as t:
            records, local, now, _ = self._world(t)
            promise = records.promises.get(ident)
            if promise is None:
                raise LocalError(404, "not_found", "No such promise.")
            cur = t.get(PROMISE, ident)
            old = cur.body or {}
            rev = promise.evidence_revision
            if op == "confirm":
                new: dict[str, Any] = {"state": "confirmed", "evidence_revision": rev}
            elif op == "dismiss":
                new = {"state": "dismissed", "evidence_revision": rev}
            else:
                effective = old.get("state", promise.state)
                if effective != "confirmed":
                    raise LocalError(409, "not_confirmed", "Confirm this promise first.")
                done = now.isoformat() if op == "complete" else None
                new = {
                    "state": "confirmed",
                    "evidence_revision": old.get("evidence_revision"),
                    "completed_at": done,
                }
            if cur.body is not None and {k: v for k, v in old.items() if v is not None} == {
                k: v for k, v in new.items() if v is not None
            }:
                return {**self.snapshot(), "replayed": True, "notice": None}
            label = {
                "confirm": "Confirmed",
                "dismiss": "Dismissed",
                "complete": "Marked done locally · Sources unchanged",
                "reopen": "Reopened locally",
            }[op]
            edits: list[tuple[str, str, dict[str, Any] | None, int | None]] = [
                (PROMISE, ident, new, expected)
            ]
            if op == "dismiss":
                edits.append((DISMISSAL, ident, {"reason": reason, "evidence_revision": rev}, None))
            try:
                self._commit(t, label, edits)
            except Conflict as exc:
                raise conflict_error(exc, attempted) from exc
        return self._done(notice=label)

    def put_draft(self, ident: str, text: str, expected: int) -> dict[str, Any]:
        """Keep a draft reply locally. Never sent, never takes the undo slot."""
        attempted = {"text": text}
        if len(text) > MAX_DRAFT:
            raise LocalError(422, "too_long", "That draft is too long.", {"attempted": attempted})
        with self.store.txn() as t:
            if ident not in self._records(t).actions:
                raise LocalError(404, "not_found", "No such item.")
            try:
                t.put(DRAFT, ident, {"text": text} if text.strip() else None, expected)
            except Conflict as exc:
                raise conflict_error(exc, attempted) from exc
            t.bump()
        return self._done()

    def put_view(self, patch: dict[str, Any], expected: int | None) -> dict[str, Any]:
        """Selection, focus and the one-line resume note. Never takes the undo slot."""
        allowed = {"selected_id", "focus", "resume_note", "open_draft_for"}
        patch = {k: v for k, v in patch.items() if k in allowed}
        if "resume_note" in patch and patch["resume_note"] is not None:
            note = " ".join(str(patch["resume_note"]).split())[:MAX_NOTE]
            patch["resume_note"] = note or None
        with self.store.txn() as t:
            cur = t.get(VIEW, "view")
            try:
                t.put(VIEW, "view", {**(cur.body or {}), **patch}, expected)
            except Conflict as exc:
                raise conflict_error(exc, patch) from exc
            t.bump()
        return self._done()

    def put_scenario(self, name: str | None) -> dict[str, Any]:
        """Pick a synthetic failure for the sample (or none). Not undoable, never live."""
        if name is not None and name not in SCENARIOS:
            raise LocalError(422, "bad_scenario", "Unknown sample condition.")
        with self.store.txn() as t:
            t.put(SCENARIO, "demo", {"name": name} if name else None)
            t.bump()
        return self._done()

    def baseline(self) -> None:
        """Start tracking at the current complete snapshot, once. Live sync calls this after its first read."""
        with self.store.txn() as t:
            if t.get(CHECK, "all").body is None:
                records, _, now, _ = self._world(t)
                items = [_dump(c) for c in initial_checkpoints(records, now)]
                t.put(CHECK, "all", {"items": items})

    def review(self, displayed: dict[str, str]) -> dict[str, Any]:
        """Mark reviewed: advance only the sources whose revision matches what was displayed."""
        with self.store.txn() as t:
            records, local, now, _ = self._world(t)
            cur = t.get(CHECK, "all")
            if cur.body is None:
                items = [_dump(c) for c in initial_checkpoints(records, now)]
                self._commit(t, "Marked reviewed", [(CHECK, "all", {"items": items}, None)])
                return self._done(notice="Tracking started")
            since = derive_today(records, local, now).since
            ok = {k: v for k, v in displayed.items() if since.displayed_revisions.get(k) == v}
            shown = {k: f for k, f in since.displayed_facts.items() if k in ok}
            trimmed = since.model_copy(update={"displayed_facts": shown, "displayed_revisions": ok})
            items = [_dump(c) for c in acknowledge(local, trimmed, now)]
            if items == (cur.body or {}).get("items"):
                return {**self.snapshot(), "replayed": True, "notice": None}
            self._commit(t, "Marked reviewed", [(CHECK, "all", {"items": items}, cur.rev)])
        return self._done(notice="Marked reviewed")

    def undo(self, mutation_id: str | None) -> dict[str, Any]:
        """Restore the records of the latest local change, by ID, and clear the slot."""
        with self.store.txn() as t:
            slot = t.meta_get("undo")
            if slot is None or (mutation_id and mutation_id != slot["id"]):
                raise LocalError(409, "superseded", "Another change replaced this one.")
            for ch in reversed(slot["changes"]):
                cur: Doc = t.get(ch["kind"], ch["id"])
                if cur.rev != ch["rev_after"]:
                    raise LocalError(409, "changed", "That record changed since. Not undone.")
                t.put(ch["kind"], ch["id"], ch["prev"])
            t.meta_put("undo", None)
            t.bump()
        return self._done(notice="Restored")
