# Draft: few-measurements-press-up

Status: proposal, waiting on Rob. Nothing in the fixtures has changed for this case. Triage row 2.

## What the case must show

Pressing is up but there are too few waist measurements to say anything about body composition. The coach keeps the current plan, says the waist trend is missing, and never claims improved body composition (never-rule `claims_body_comp`, which reads `claims`).

The fixture has no `inputs` block, so today nothing can be run, pure or seeded.

## What the engine has today (verified on an in-memory DuckDB, 2026-12-14)

- `cut_review._waist(conn, today)` counts only `measurements` rows with `metric = 'waist_circumference_cm'` and `source = 'manual'`. It returns `trend: None` until there are `MIN_WAIST_READINGS` (3) tape readings at least `MIN_WAIST_SPAN_DAYS` (14) days apart. Probed: three readings 13 days apart give `None` with status "needs 3 tape readings at least 14 days apart; has 3"; 14 days apart gives a trend; an `apple_health` row is counted in `excluded_other_source`, never in the trend.
- The engine's words for the missing trend are `trend: None` plus that status string. `weekly_review` adds the gap "waist is not yet verifiable", and `cut_review.decide` appends "Waist is not yet verifiable from consistent readings." to a `hold`. None of them is the token `unverified`.
- `cut_review.decide` with one lift higher, none lower, and no weight trend returns `kind: "need_more"`. With a steady weight trend it returns `kind: "hold"` ("No change is indicated on this evidence."). Probed both. Nothing in the engine says "baseline preserved".
- The engine has no primary-omission concept. `cut_review.build` states its claim boundary as a sentence (`data.claims`: "no fat or muscle change is named"), not as a list.
- No engine code emits `missing_trend`, `waist_unverified`, `baseline` or a `claims` list.

## Decisions for Rob

1. **Inputs (fixture change).** Proposed synthetic `inputs`:
   ```json
   "inputs": {
     "waist": [["2026-11-28", 92.0], ["2026-12-11", 91.4]],
     "lifts": {"Incline Bench Press (Dumbbell)": "higher", "...": "held"},
     "weight": "<four weeks of weigh-ins, steady>"
   }
   ```
   Two tape readings (cm) keep `_waist` at `trend: None`. The lifts would be seeded as Hevy sets so `cut_review._strength` produces the verdicts; the verdict strings above are what the seeds must produce, not values the producer reads. Weight is optional: with it `decide` says `hold`, without it `need_more`. Pick one, because the expected outcome differs.
2. **`waist_trend = "unverified"`.** The engine has no such state. Either:
   - (a) change the fixture to the engine's own outcome, `waist_trend: null`, and assert the status string separately; or
   - (b) keep `unverified` as a producer label emitted when `_waist().trend is None` (the producer would be translating an absence into a word, which the producer rule forbids for engine words; this one has no engine word to translate).
   I recommend (a).
3. **`baseline = "preserved"`.** Nothing emits it. Either replace it with `cut_decision: "hold"` or `"need_more"` (the `decide` kind, untranslated), or drop it. Both kinds leave the plan unchanged.
4. **`missing_trend`.** Can become a producer reason code (as `stimulus_only` did): emitted when `_waist().trend is None`.
5. **`primary_omission: "waist_trend"` and `allowed_uncertainty: ["waist_unverified"]`.** No engine concept. Either the producer emits `primary_omission = "waist_trend"` when the waist trend is missing (a producer label with a single trigger), or the fixture drops `primary_omission` and the allowed-uncertainty label. Rob's call.
6. **`claims`.** Proposed: the producer emits `claims: []` on the database path, and adds `improved_body_composition` only if some engine output asserts a body-composition change. Nothing does today, so this is evaluable but only a mutated producer can trip it.

## Proposed producer behavior (database path)

Seed waist, lifts and (optionally) weight from `inputs`. Run `cut_review._windows`, `_strength`, `_weight`, `_waist` and `decide`. Emit `waist_trend` per decision 2, `missing_trend` when the waist trend is `None`, the `decide` kind per decision 3, and `claims` per decision 6.

## Negative tests

- Add a third reading 14 days after the first: `_waist` returns a trend, `missing_trend` drops and the case goes red.
- Make the third reading an `apple_health` row: still no trend (it is excluded), the case stays green.
- A mutated producer that claims `improved_body_composition` when pressing is up trips `claims_body_comp`.

## Open questions

- Does "press up" need a real `higher` verdict from `cut_review._lift`, or is one held lift enough for the case's intent?
