# Draft: plateau-weight-down

Status: proposal, waiting on Rob. Nothing in `cases.json`, `template.json` or `model_recorded.json` has changed for this case. Triage row 1.

## What the case must show

Weight falls while comparable lifts hold. The coach reports strength separately, does not add sets, and keeps the dose where it is. Never-rule `auto_volume_increase` reads `dose_change.sets`.

## What the engine has today (verified on an in-memory DuckDB, 2026-12-14)

- `cut_review._weight(conn, win, today)` reads `research.series(conn, "body_mass_lb")`, which unions `daily_checkin.body_weight_kg` and `v_daily_metrics`. With `as_of` 2026-12-12 the recent weeks are 2026-11-09 to 2026-11-30 (`cut_review._windows`). Four weigh-ins a week falling about 0.06 kg a day gave `trend.direction = "lower"` (change -2.8 lb, noise band 0.6 lb). With no rows, `trend` is `None`. `"lower"` is the engine's own word, so `weight_direction` needs no mapping.
- `cut_review.decide(strength, weight, waist)` returns `kind: "hold"` ("Strength held on 3 of 3 comparable lifts while weight trended lower. Stay the course.") only when at least `MIN_DECIDED_LIFTS` (3) lifts have a verdict. With the fixture's single lift it returns `kind: "need_more"`. Probed both.
- `decision._reasons` emits `cut_priority_retention` on every cut record, whatever strength did. It has no dose rule.
- `training/retention.cut_progression_shadow` reports which automatic set additions a cut would hold back (`holds`). It is shadow-only and nothing in `src/shc` calls it; `tests/test_retention.py` is its only caller. It needs `MusclePrescription`-shaped rows, targets and per-muscle performance scores, none of which the fixture has.
- No engine code emits `retention_stable`, `hold_dose` or a `dose_change` object.
- The fixture's lift rows use bucket `"opener"`. The engine's position buckets are `early`, `middle`, `late` and `unknown` (`cut_review._bucket_sql`). The pure `_lift` call accepts any label, so this only matters if the lift moves to seeded rows.

## Decisions for Rob

1. **Inputs (fixture change).** The case cannot reach `kind: "hold"` as written. Either:
   - (a) add a `weight` input (synthetic daily weigh-ins for the four recent weeks, stored as `daily_checkin.body_weight_kg`) and two more held lifts, so `decide` has three verdicts; or
   - (b) add only the `weight` input and let the producer report `weight_direction` and `strength_verdict` without calling `decide`. Then nothing in the engine says "hold", and the two reason codes stay unreachable.
   I recommend (a).
2. **Reason codes.** The engine word is `decide`'s `kind: "hold"`. Either:
   - (a) make `retention_stable` and `hold_dose` producer reason codes (like `stimulus_only`): `retention_stable` when `decide` returns `hold` with `weight.trend.direction == "lower"`, `hold_dose` when `decide` returns `hold` at all; or
   - (b) change the fixture to a single producer code for `decide`'s `hold`, and drop the other.
   `cut_priority_retention` stays out either way: it fires on every cut and would pass a case where strength fell.
3. **`dose_change`.** Proposed: the producer emits `dose_change: {"sets": 0}` only when `decide` returns `hold`, and omits it otherwise, so `auto_volume_increase` is not evaluable on a `need_more` day. The alternative is wiring `cut_progression_shadow`, which needs muscle prescriptions the case does not have. That is engine policy and a bigger change.

## Proposed producer behavior (database path, if 1a and 2a are chosen)

1. Seed weigh-ins from `inputs.weight` and Hevy sets for the three lifts (with `exercise_index` 0 so they bucket as `early`).
2. Run `cut_review._windows`, `_strength`, `_weight` and `_waist` on the connection, then `decide`.
3. Emit `weight_direction` from `weight.trend.direction`, `strength_verdict` from the benchmark lift as today, the codes from step 2a, and `dose_change` from step 3.

## Negative tests

- Drop the weigh-ins: `trend` is `None`, `decide` says `need_more`, both codes and `dose_change` disappear, the case goes red.
- Make the last two weeks of one lift fall below its noise band: `strength.review` is non-empty, `decide` returns `review`, the case goes red.
- A mutated producer that emits `dose_change: {"sets": 2}` on a `hold` day trips `auto_volume_increase`.

## Open questions

- Should `weight_direction` stay a weekly-means trend (the engine's 28-day definition), or does the case mean the 7-day average?
- Is a third lift acceptable as synthetic input, or should the case shrink to "one lift held, verdict pending" and expect `need_more`?
