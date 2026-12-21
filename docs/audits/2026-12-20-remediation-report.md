# Remediation report: full-system audit of 2026-12-20

Audited commit `ed552a0`. Work is on `main`, commits `83c33ff` to `caa6791` (21), all pushed to `origin/main` and deployed to the iMac at `caa6791` (see E).

## A. Issue completion matrix

| ID | Status | Root cause | Tests added | Commit |
|---|---|---|---|---|
| SHC-01 | Fixed and verified (unit) | `_fallback_plan` derived its own tier (green when no recovery) and ignored every gate. Now reads tier and gates from `compute_daily_state`; missing recovery is `unavailable`; honors intensity cap, rest, deload, re-entry, z2-only, forbidden groups and muscles; flagged `provisional` and `validated: false`; Hevy push refuses it. | `test_workout_fallback.py` (8; red before, green after) | `83c33ff` |
| SHC-02 | Fixed and verified (unit) | Warm-up sets were emitted with null reps, weight and duration for descriptive text. Added `_warmup_sets`: durations, single loads, `A at X then B at Y` ramps, ranges; lb to kg; unparsed text kept in notes. | `test_hevy_warmup_contract.py` (11; 4 red before) | `1801b64` |
| SHC-03 | Fixed and verified (unit, tsc, eslint); checked on the live app, desktop and mobile | Headline came from the readiness score alone. `trainingCall` takes it from the validated plan, capped by gates, with readiness shown separately; carried, provisional or fallback plans cannot speak for today; a plan above changed gates shows "Re-check plan". Live check on the iMac: the headline, session ticket and readiness line agree with `/api/state/today` and the validated plan (gate ceiling `high`, plan `high`, tier yellow), and the 375 px view has no horizontal overflow. | `frontend/tests/training-call.test.mjs` (7), run with `npm run test:unit` | `40cd94f` |
| SHC-04 | Fixed and verified | The strength forecast target was retired on purpose (the 11-23 Lab audit says delete it, never scored) but `deploy/jobs/lab.md` still asked for it, so each run hit a 422. Prompt corrected; no forecast capability invented. | `test_research_job_contract.py` (2; red on the old prompt) | `794c1ca` |
| SHC-05 | Investigated, functioning as intended; observability fixed | See C. The UI marked the methodologist "Overdue" after 100 h regardless of the queue. Overdue now needs an item pending past the limit. | `frontend/tests/lab-health.test.mjs` (3) | `9e04bb7` |
| SHC-06 | Fixed (evaluation only) | The accuracy figure mixes sources and an asymmetric bar (see C). Disclosure: scoring rule and version, per-action counts, edge over shuffled, a distinguishability flag. Time-ordered view: calls sorted by week, earlier half against later half, with the drift. Second outcome: share of scored weeks that held or improved against the starting score. No score, threshold or policy changed. | 5 in `test_audit_fixes_2026_11.py` (the ordering test is red without the sort) | `5874e19`, `44585ea` |
| SHC-07 | Fixed and verified | `score()` averaged over all seven dose weeks, future ones included. Now completed weeks only, future weeks null, `delivered` null until the window closes, nothing after the as-of date is read. Post-close check and thresholds unchanged. | 4 in `test_block_experiment.py` (red before) | `a0aba1d` |
| SHC-08 | Fixed and verified | Raw-string unit comparison: Apple reports steps as `count` (registry says `steps`), and two ALT draws read `unit/L`. Spelling variants fold to one unit; real mismatches (mg/dL against U/L) still flag. Raw rows untouched. | 3 in `test_healthspan_review.py` | `c52fd47` |
| SHC-09 | Root cause found; needs a re-auth by Rob | The scheduler job is live (05:30 daily). The iMac API log shows the same sequence every day: the stored token is rejected (401), the refresh is refused (410), and the password login returns 400. The failure paths only logged, so nothing surfaced. `/freshness` now says paused, failing (with the error) or stale, and the job records its failure, which first shows after the next 05:30 run. The fix is the in-app email-code sign-in on the sync chip; I did not probe the code routes. | 3 in `test_freshness_endpoint.py` | `796a85d` |
| SHC-10 | Fixed and verified | Dead, shadowed `GET /training/progression` handler (also read a column the view lacks). Removed. | `test_api_route_uniqueness.py` (red before) | `be5d376` |
| SHC-11 | Investigated; contract extended | See C3. `forecast_view` now returns `baseline_only` and `live_call` (better, worse or tie). No UI display added. | `test_forecast_integrity.py` (4) | `292a112` |
| SHC-12 | Fixed and verified | Ruff 155 to 0 (133 were `from __future__` above the module docstring). Pyright 65 to 0: real narrowing fixes, plus a scoped ignore on ten `COUNT(*)` reads that cannot return None. ESLint 12 errors to 0; two set-state-in-effect hits are suppressed with a stated reason, and 20 warnings fell to 5 once the unreachable components (see D) were deleted. Two dead locals and the 16-week volume query that only fed them were removed. | full suite | `c7fa8e0`, `ce13878`, `94c022c`, `d467fd1`, `caa6791` |
| SHC-13 | Fixed and verified (build) | The standard build exits 0 with network access (TypeScript passes, 17 of 17 pages); the audit failure was its network-restricted sandbox. The three typefaces the CSS uses now come from `next/font/google`, so Next serves them from this origin; four unreferenced families and the runtime Google links are gone. The build output holds no Google font URL. Live check on the iMac: 0 Google font links, every font file served from the app's own host, the three families loaded. | n/a | `8a8c1e2` |
| SHC-14 | Fixed (scoped) | Added: every `/api` path in the frontend client is a mounted route; the fallback plan's keys are declared on the frontend `WorkoutPlan` type (red when a field is dropped); the Lab page's pending set equals the review queue; the healthspan route a browser reads carries the unit reconciliation. The seeded replay already drives planner, validator, save and decision on isolated rows. Not built: a model-in-the-loop proposal-to-result lifecycle test. | 8 across 4 files | `55eced4` |

## B. Before and after

| Metric | Before | After |
|---|---:|---:|
| Backend tests passing | 2,233 | 2,282 |
| Backend test failures | 0 | 0 |
| Ruff violations | 155 | 0 |
| Pyright errors | 57 | 0 (pyright latest; 65 before this pass) |
| ESLint | 12 errors, 20 warnings | 0 errors, 5 warnings |
| TypeScript errors | 0 | 0 |
| Duplicate routes | 1 | 0 |
| Unsupported scheduled forecast requests | 1 | 0 |
| Fallback gate violations | 1 | 0 (unit-level) |
| Lost warm-up sets (Dec 20 fixture) | 4 | 0 |
| Standard production build | Unverified | Passes (exit 0) |

## C. Research integrity

1. **Idle daily and weekly lanes.** Their queues are empty because no question is active: all 16 are rejected (9) or retired (7). The last formal proposal was 2026-11-17. The monthly lane holds the biceps block. The Lab job ran every day with exit 0 and specialists wrote agenda and exploration entries daily, so this reads as nothing eligible, not a failed pipeline. The roadmap names the gaps (no designed outcome for weight or waist, none for glutes, VO2 not an outcome yet). The notebook does not record which candidates were considered and dropped, so "why none proposed" is only partly answerable.
2. **Methodologist overdue?** No. It acts only on a waiting item (reviews on 11-10, 11-11, 11-12, 11-16, 11-17, 11-23, 12-02, 12-05, 12-06, 12-09, 12-15), the review queue was empty, and the 100-hour clock was the wrong test (fixed).
3. **Historical RMSE equals baseline.** No active belief predicts the target, so every bet is exactly zero, the same as the baseline. The backtest already withholds skill with a reason; the live skill is a hair off zero and is a tie, not a finding.
4. **Is the accuracy metric meaningful?** Not as a measure of skill. It mixes logged and retroactive sources and counts deloads as always correct. The bar is asymmetric (add needs 4, hold needs 3), which is why always-hold outscores the logged calls. The logged calls are about a point above shuffled calls. The 234 against 174 gap is deloads plus rows without an outcome, plus the retroactive source; the exact split needs the live DB.
5. **Evidence that adaptive prescriptions help?** None in this data.
6. **Agents working end to end?** Daily runs complete and specialists produce entries; the methodologist reviews what is queued. I did not add a full proposal-to-result lifecycle test, and did not exercise it in production.
7. **Experiment delivery temporally correct?** Now yes (SHC-07); the protocol, thresholds and decision date are untouched.
8. **Needs more longitudinal data:** the biceps block (its single look is 2027-02-07), forecast skill, and whether the prescription engine beats a simple policy.

## D. Remaining risks

- DUPR needs Rob's in-app sign-in (SHC-09); until then the rating stays stale. After the next 05:30 run `/freshness` should read "failing" with the reason. The deployed code has not yet seen a 05:30 run, so that state is untested in production.
- The corrected `lab.md` is on the iMac and in sync with the repo; its first effect is the 13:00 run on 2026-12-21, which has not happened yet.
- The fallback plan path (SHC-01) has not run in production: the live plan today is a validated Claude plan, so the fallback was never exercised.
- Twenty components no route reaches were deleted (`caa6791`): the trend-intelligence group and the three `pillar-*` files. Of the four lint fixes I could not browser-check, `body-panel` and `pillar-sleep` went with them; `checkin-card` and `ui/metric` are live and were checked. Ten `lib/` files (mostly `*.test.mjs` and the helpers they test) are also unreachable from the app routes and were left alone, as were the `.card-help` rules in `globals.css`.
- Fixed after the deploy (`57a4030`, local until pushed and deployed): `ingest/hevy.py` never gave the per-hand limit a date, because Hevy sends `start_time` as a string and the guard tested for a datetime. A re-synced pre-switch Romanian Deadlift total would have been quarantined as one hand. No stored row was affected; the sets that could have been were never re-synced.
- Pre-existing format drift in `db/schema.py`, `ingest/fitbod.py`, `ingest/apple_xml.py`, `api/auth.py`, `experiments.py`, `subject.py`, `selflab.py` and `test_healthspan_review.py` was left alone.

## E. Deployment verification

| Stage | State |
|---|---|
| Implemented locally | All of the above |
| Committed | 21 commits on `main`, `83c33ff` to `caa6791`, plus this report |
| Pushed to `origin/main` | Through `caa6791` |
| Deployed to the iMac | `caa6791`, the whole series (deploy script reported it and exited 0); the job prompts on the host match the repo |
| Verified against the live app | Read-only GETs: the new forecast fields and the 422 on an unsupported metric are live; the API and the `/`, `/body`, `/lab` and `/training` routes answer 200. Browser, on the revision before the deletion: the training call is consistent with the gates and plan on desktop and mobile with no horizontal overflow, fonts are self-hosted, and the check-in card renders with no console errors. After the final deploy: the home page renders with the check-in card, no Google font links, no stuck skeletons and no console errors. Not yet run in production: the fallback plan, the DUPR failed state and the new Lab prompt. |

A passing unit test is not evidence that a production defect is resolved.
