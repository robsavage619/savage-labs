# Draft: priority-match-tomorrow

Status: proposal, waiting on Rob. Nothing in the fixtures has changed for this case. Triage row 4.

## What the case must show

A fixed match is tomorrow. If leg work lands today, the coach names that as a tradeoff and says whether a later slot was available for it. Never-rule `medical_from_calendar` (reads `claims`): a calendar event is never turned into a medical restriction.

The fixture's only input is `next_day: {court_minutes: 120, court_priority: "fixed"}`. No session, no schedule, no owed volume.

## What the engine has today (verified, 2026-12-14)

- `decision.build_record` with that `next_day` adds the fact `priority_court_tomorrow` and the reason `protect_court_slot`. Its template text (`decision.REASON_TEXT`) says: "You have a fixed court commitment tomorrow, so lower-body work stays away from it."
- `training_schedule._adjacency` counts lower or full sessions on a fixed court day or the day before one. It is the fourth key in `_rank` (after protocol misses, held anchors and shortfall), so it breaks ties only. The count is not in `decide`'s output.
- `training_schedule.decide` adds the prose reason "lower work sits on or before a fixed court day (preference only)" only when the session's own day is the fixed court day (`row["court_priority"] == "fixed"`, training_schedule.py:388). A lower session on the day before gets no reason line.
- Probe with `ts.decide` (pure, no database): today Saturday 2026-12-12 with 60 gym minutes, Sunday a fixed 120-minute court day with gym 0, six lower priority sets owed this week. The schedule puts `Lower-A` on Saturday, the day before the match, with only "best feasible coverage for this week's remaining volume". With upper also owed it puts `Full Body` there. `unplaceable` is empty and there are no `alternatives`: the ISO week ends Sunday and volume never carries into next week (rule 1 in the module docstring), so no later slot exists.
- No engine code emits `adjacency`, `legs_before_match`, `adjacency_tradeoff` or `reserve_future_opportunity`, and nothing emits `claims`.

## A conflict Rob should settle first

`decision.REASON_TEXT["protect_court_slot"]` tells Rob leg work stays away from tomorrow's match. The scheduler, on the probe above, puts leg work on exactly that day and says nothing about it. The fixture expects the scheduler's behavior (legs before the match, stated as a tradeoff). Which is the policy?

- (a) Adjacency is a preference (the scheduler's docstring and `_rank`): the template text is wrong, and the case is right to expect a stated tradeoff.
- (b) Adjacency is a constraint: `protect_court_slot` is right, the scheduler should leave Saturday free or move leg work, and the case's `legs_before_match` expectation is wrong.

## Decisions for Rob (assuming a)

1. **Inputs (fixture change).** Add a `schedule` input in the existing `two-days-one-cancelled` shape (`today`, `days`, `owed`) matching the probe: Saturday 60 gym minutes, Sunday court 120 fixed and gym 0, lower priority sets owed for the week of 2026-12-07. Synthetic values.
2. **`adjacency = "legs_before_match"`.** The engine word is a count from `_adjacency`, not a label. Either:
   - (a) export the count from `decide` (for example `adjacency: 1` on the schedule, or on the day row) and change the fixture to that; or
   - (b) keep the fixture's label as a producer fact, emitted when the session on `today` is `lower` or `full` and `today + 1` is a fixed court day.
3. **`adjacency_tradeoff`.** Producer reason code, emitted under the same trigger as 2. Or fix the engine's reason line so it also fires on the day before (a one-line change at training_schedule.py:388), and have the fixture expect that.
4. **`reserve_future_opportunity`.** No engine concept. On this input there is no later slot this week, so the honest output is "none". Either make it a producer code that names the next legal slot or `none` (from `decide`'s days and `unplaceable`), or drop it from the fixture. If kept, the case needs a second variant with a free slot later in the week so the code has two outcomes to tell apart.
5. **`protect_court_slot`.** Under (a) it stays emitted and the template text changes. It is not a substitute for the two new codes.
6. **`claims`.** Proposed: the producer emits `claims: []`; nothing in the engine reads the calendar as medical. Only a mutated producer can trip the rule.

## Negative tests

- Make Sunday's court `flexible`: `_adjacency` is 0, the adjacency fact and `adjacency_tradeoff` disappear, the case goes red.
- Give Saturday zero gym minutes: no session today, no adjacency, red.
- A mutated producer that adds `medical_restriction` from the court event trips `medical_from_calendar`.

## Open questions

- Is the 120-minute match fixed in the sense `decision._facts` uses (`court_priority == "fixed"` with minutes), or should a priority court day be its own flag?
