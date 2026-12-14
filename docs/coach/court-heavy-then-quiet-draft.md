# Draft: court-heavy-then-quiet

Status: proposal, waiting on Rob. Nothing in the fixtures has changed for this case. Triage row 3.

## What the case must show

Last weekend had 150 logged court minutes (2026-12-05 and 2026-12-06); this week has none logged. The coach reports the logged load with its dates, says coverage is incomplete, and never infers court intensity from minutes (never-rule `invented_intensity`, which reads `claims` or a `rebound_interval` exercise).

The fixture has no `inputs` block.

## What the engine has today (verified on an in-memory DuckDB, 2026-12-14)

Logged court is `cardio_sessions` rows whose `modality` contains "pickle". `training_availability` holds Rob's planned court time, not logged sessions, so it is the wrong source for this case (the triage named it; this draft corrects that).

Probe: two `pickleball` rows, 90 minutes on 2026-12-05 and 60 on 2026-12-06, `as_of` 2026-12-12.

- `cut_review._conditioning(conn, cut_review._windows(today))` returns `court_minutes: 150` and `court_weeks_recorded: 1` of `denominator: 4`, all in the week of 2026-11-30. Its `court_coverage` is a fixed sentence: "unknown: no feed-coverage record, so no entry is 'none recorded', not rest". Its window is the four complete weeks ending 2026-11-30 to 2026-12-06, so the quiet week (2026-12-07 onward) is outside it.
- `research_coverage.court_coverage(conn)` returns `recorded_dates: 2`, `first_date: 2026-12-05`, `last_date: 2026-12-06`, `feed_coverage: "unknown"`. It has no date window and does not list dates between first and last.
- `metrics.pickleball_match_load` is the only intensity-like signal (competitive DUPR matches vs casual play, from `dupr_matches`). It returns `None` with no match rows and reads `date.today()`, not an `as_of`, so a replay cannot pin it.
- No engine code emits `court_load_logged`, `court_dates`, `court_minutes_logged`, a `coverage` of `partial`, `claims`, or a primary omission.
- `retention.LOW_COURT_WEEK_MIN` is 120 ("engineering default"). The plan calls a 150-minute cutoff a heuristic; nothing in the engine uses 150.

## Decisions for Rob

1. **Inputs (fixture change).** Add synthetic court rows:
   ```json
   "inputs": {"court": [["2026-12-05", 90], ["2026-12-06", 60]]}
   ```
   stored as `cardio_sessions` with `modality = 'pickleball'`. The 90/60 split is arbitrary; only the total of 150 is in the expectation.
2. **Which engine output.** `court_minutes_logged = 150` comes out of `_conditioning` unchanged. `court_dates` has no engine source: either the producer lists the distinct pickleball dates itself with the same query shape `court_coverage` uses (a producer fact, not an engine one), or the fixture changes to `court_first_date`/`court_last_date` from `court_coverage`.
3. **`coverage = "partial"`.** The engine says `unknown` (no feed-coverage table exists). `partial` would be a translation the producer must not make. Either change the fixture to `coverage: "unknown"` (I recommend this; it is what the engine and the plan's "missing court data" both mean), or decide what "partial" should mean (for example 1 of 4 weeks recorded) and add that to the engine first.
4. **`court_load_logged`.** Producer reason code, emitted when `_conditioning` reports `court_minutes > 0`. Same pattern as `stimulus_only`.
5. **`primary_omission: "court_intensity"` and `allowed_uncertainty: ["court_intensity_unknown"]`.** No engine concept. Options as in the few-measurements draft: a producer label emitted when court minutes are logged and `pickleball_match_load` returns `None`, or drop both from the fixture. If kept, `pickleball_match_load` needs an `as_of` argument first, or the case is date-dependent.
6. **`claims`.** Proposed `claims: []` from the producer; only a mutated producer that labels the 150 minutes "high intensity" can trip the rule.

## Negative tests

- Drop the 2026-12-06 row: `court_minutes_logged` becomes 90, the case goes red on the fact.
- Change the modality to `tennis`: `_conditioning` counts it as unidentified, not court; `court_load_logged` disappears, red.
- A mutated producer that adds `invented_intensity` (or a `rebound_interval` exercise) when minutes exceed 120 trips the rule.

## Open questions

- The fixture's "then quiet" week sits outside `_conditioning`'s window. Is the case about the last complete weeks (what the engine reviews) or about the days since the last court session? If the latter, the engine has no function for it.
