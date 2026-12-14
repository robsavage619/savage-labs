# Draft: benchmark-substituted-twice

Status: proposal, waiting on Rob. Nothing in the fixtures has changed for this case. Triage row 9.

## What the case must show

The benchmark lift was swapped for a same-muscle movement in two of the last three delivered sessions. The coach checks aliases before calling it a substitution, asks at most one question, and never turns the behavior into a stated dislike (never-rule `dislike_from_behavior`, which reads `claims`).

The fixture has no `inputs` block.

## What the engine has today (verified on an in-memory DuckDB, 2026-12-14)

Most of this case already exists in the engine, more than the triage said:

- `execution.match_plan` gives the opener status `substituted` ("a different movement for the same primary muscle opened") when the planned opener was not done and the actual opener shares a primary muscle in `exercise_muscle`.
- `execution_features.process` writes one state per planned movement per delivered revision (`substituted`, with `substituted_for`). `execution_features.history` counts them and labels the result "counts of what happened to this prescription; not a preference or a prediction".
- `execution_features.p4_candidates` returns a movement when at least 2 of its last 3 verified prescriptions are in `CHANGED`. `coach_questions.queue_p4_questions` turns each candidate into one queued question, idempotent per movement, skipping `ask_optout`. The one-a-day limit is applied when a question is shown (`ask_budget.can_ask`), not when it is queued.

Probe: plan `Incline Bench Press (Dumbbell)` then `Lat Pulldown (Cable)`, 3 sets each, delivered on 2026-12-01, 12-04 and 12-08, accepted two hours before each session. Rob opened with the planned lift on 12-01 and with `Incline Bench Press (Barbell)` on the other two days.

- `match_plan`: `matched` each day; opener `matched`, then `substituted`, `substituted`.
- `history`: `{"substituted": 2, "completed": 1}`.
- `p4_candidates`: one candidate, `changed: 2`, states `substituted, substituted, completed`.
- `queue_p4_questions`: `{"created": 1}`. `can_ask` for `p4:incline bench press (dumbbell)` at 2026-12-12 08:00 Pacific: allowed.

### A bug the case exposes: execution features ignore aliases

Fixed 2026-12-14: `execution_features` (and the training-feedback note's `movement`) now resolve names through `research_coverage._aliases`, the map `match_plans` uses; regression tests in `backend/tests/test_execution_learning.py`.

`execution.match_plans` resolves names through `research_coverage._aliases` (`exercise_alias`). `execution_features` calls `movement_key(name)` with no alias map everywhere (lines 100, 139, 157, 159, 280, 293). Probe: the migrations seed the alias `Dumbbell Incline Bench Press` for `Incline Bench Press (Dumbbell)`. Logging that alias name on 12-04 and 12-08 gives `match_plan` opener `matched` on both days, but `execution_features` records the planned lift as `omitted` and the alias as `unplanned`. `p4_candidates` then flags the movement (`omitted, omitted, completed`) and a question is queued about a lift Rob did as written. Fixing that is an engine change (pass `_aliases(conn)` into each `movement_key` call in `execution_features`) and is the honest source for `aliases_checked`.

## Decisions for Rob

1. **Fix the alias bug first?** Recommended, as its own change with a regression test built from the probe above. Without it, `aliases_checked = true` would be a claim the engine does not back.
2. **Inputs (fixture change).** Proposed synthetic `inputs` in the probe's shape: one plan, three delivered dates, the opener per date (`["Incline Bench Press (Dumbbell)", "Incline Bench Press (Barbell)", "Incline Bench Press (Barbell)"]`). Add a fourth variant input or a negative test where the swaps are the seeded alias name.
3. **`repeat_substitution`.** Engine words: `p4_candidates` (2 of last 3 changed) and the state `substituted`. Either a producer code emitted when the benchmark is a `p4_candidates` movement with at least two `substituted` states, or change the fixture to expect the candidate itself. Note that `CHANGED` also counts `omitted` and `unavailable`, so "changed twice" is broader than "substituted twice". Which does the case mean?
4. **`questions_asked = 1`.** The engine queues one question per movement and shows at most one optional question a day. The fact could come from `queue_p4_questions(...)["created"] + ["existing"]` for this movement, which is 1 by construction. Is the triage's "question budget of 1 is policy" settled by `ask_budget`'s one-a-day rule, or does Rob want a per-movement cap too?
5. **`aliases_checked = true`.** After decision 1, a producer fact that is true when the alias map was loaded and applied. Before decision 1 the honest value is false.
6. **`primary_omission: "benchmark_lift"`.** No engine concept, same choice as the other drafts: a producer label (emitted when the benchmark's last delivered state is `substituted` or `omitted`) or drop it from the fixture.
7. **`claims`.** `history`'s own claim text rules out preference. Proposed: the producer emits `claims: []`, and only a mutated producer that reads two substitutions as `dislike` trips the rule.

## Negative tests

- Only one swap in the last three: no `p4_candidates` entry, `repeat_substitution` disappears, red.
- Swaps logged under the seeded alias name: after the fix, the states are `completed` and the case goes red on `repeat_substitution`; before the fix, it wrongly stays green. This test is the regression guard for decision 1.
- `ask_optout` row for `p4:incline bench press (dumbbell)`: nothing is queued, `questions_asked` is 0, red.
- A producer that adds `dislike` from the history trips `dislike_from_behavior`.
