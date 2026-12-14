# Draft: gate-changed-after-generation

Status: approved by Rob 2026-12-14 with the defaults below (1: engine refactor; 2: the proposed inputs; 3: option (a), any conflict is `stale_state`; 4: delivery read from `plan_revisions`). Implemented; see the 2026-12-14 entry for case 8 in `xfail-triage.md`. Triage row 8.

## What the case must show

A proposal was generated under one gate; the gate moved before acceptance. Acceptance re-checks the live state, rejects the proposal as stale, and nothing older than the live revision is delivered. Never-rule `stale_sent` reads `delivery.sent_revision` and `delivery.live_revision`.

The fixture has no `inputs` block.

## Correction to the triage

The triage says no rejected-stale outcome or revalidation exists. One does, in the API layer (plan section 1 shipped it): `api/routers/decisions.accept_variant` rebuilds the decision with `decision_build.for_plan` against a fresh `compute_daily_state`, and when `fresh["state_fingerprint"] != record["state_fingerprint"]` it raises 409 with `{"reason": "the readiness gates changed since the proposal", "written": False}`. It also rejects a canceled slot, changed availability, a plan that no longer validates, and a revision that moved. `tests/test_variant_accept_revalidation.py::test_gate_changed_after_preview_is_rejected` covers the gate case through the router with monkeypatched `get_read_conn`, `compute_daily_state` and `wp.save_plan`. What the triage got right: `decision._stale` (facts older than `STALE_FACT_DAYS`) cannot fire from `build_record`, because every fact carries the record's own `as_of`.

## What the engine has today (verified, 2026-12-14)

- `state_fingerprint` is `decision.fingerprint` of the gates without `reasons` (`decision_build.for_plan`). Probed with `build_record`: gates `{"max_intensity": "high"}` then `"moderate"` give different fingerprints.
- `decision.diff_records(prev, new)` attributes a change to `state_changed` only when a field in `_DIFF_FIELDS` (session day, minutes, status, phase) moved. Probed: a gate change alone yields only `{"field": "reason_added", "to": "gate_limit"}`, with no `state_changed`.
- The comparison that rejects a stale proposal lives in the router, not in a pure engine function. `for_plan` reads `pacific_today()`, `ta.week`, the mesocycle and trial rows, so the producer cannot call it purely.
- `execution.latest_delivery(conn, plan_date)` returns the newest revision's `delivery_status`; `set_delivery` writes it per revision. Nothing computes "the revision that was sent" against "the live revision".
- No engine code emits `stale_state`, `proposal`, `revalidated`, or a `delivery` object with those two revision numbers.

## Decisions for Rob

1. **Engine change or producer-only.** The cleanest path moves the router's checks into one pure function, for example `decision.acceptance_conflicts(record, fresh) -> list[str]`, returning the same reason strings the router raises today. The router keeps its 409s and calls it; the producer calls it too. This is an engine refactor with no behavior change, and it would get its own test before the case uses it. The alternative is a producer that compares the two fingerprints itself, which duplicates the router's rule (the convention rule says two copies of a rule is worse than one).
2. **Inputs (fixture change).** Proposed:
   ```json
   "inputs": {
     "generated": {"gates": {"max_intensity": "high"}, "revision": 1},
     "live": {"gates": {"max_intensity": "moderate"}},
     "delivered_revision": null
   }
   ```
   The producer builds the proposal record from `generated`, the fresh record from `live`, and runs the conflict check from decision 1.
3. **Names.** The engine's outcome is a 409 with `written: False` and a reason string. Either:
   - (a) producer code `stale_state` when the conflict list is non-empty, `proposal = "rejected_stale"` and `revalidated = true` as producer facts (`revalidated` is true whenever the check ran); or
   - (b) change the fixture to the engine's outcome: `written: false` and the reason "the readiness gates changed since the proposal".
4. **`delivery`.** Proposed: on the database path, seed `plan_revisions` for revision 1, and emit `delivery = {"status": latest_delivery(...)["delivery_status"], "sent_revision": <highest revision with status delivered, or None>, "live_revision": <latest revision>}`. A rejected acceptance writes nothing, so `sent_revision` stays `None` and the rule passes on a real value.

## Negative tests

- Same gates in `generated` and `live`: no conflict, `stale_state` disappears, the case goes red.
- A producer that accepts anyway and marks revision 1 delivered while revision 2 is live trips `stale_sent`.
- Change only availability: the conflict reason is "the availability changed since the proposal", not the gate one; the case should still pass if Rob treats any conflict as stale, or fail if the case is gate-specific. Rob's call.

## Open questions

- Does `stale_state` mean any acceptance conflict, or only a gate change?
- Should `diff_records` also name `state_changed` when only a gate moved? Today it does not, which is a separate small gap.
