# P6 wiring: evaluation, rubric, release checks

New files only. None of it runs at request time or writes to a live database.

| File | Purpose |
| --- | --- |
| `backend/src/shc/coach_eval.py` | offline harness: `evaluate(fixture, decision)`, `run(fixtures, producer)`, 12 never-rules, `plan_legal` |
| `backend/src/shc/coach_rubric.py` | five 0-2 items, hard fails, blinded pairs, human-only approval, failure to fixture |
| `backend/src/shc/release_check.py` | `python -m shc.release_check`: migration prefixes, fresh and upgrade databases, unregistered routers |
| `backend/tests/fixtures/coach_eval/cases.json` | the 12 brief cases (synthetic): as-of, phase, gates, library, capacity, expected, never, trip patch |
| `backend/tests/fixtures/coach_eval/template.json`, `model_recorded.json` | recorded synthetic decisions for the same cases |
| `backend/tests/test_coach_eval.py` | 20 tests |
| `docs/audits/pc-p6-release-checklist.md` | the manual and host steps the script cannot do |

## What the harness proves, and does not

It proves the checking logic: exact facts, plan legality against the fixture's own library, capacity and gates, reason codes, primary omission, allowed uncertainty, and that each of the 12 never-rules fires on a decision built to break it. The recorded decisions are hand-written synthetic data, not output of the real planner. **No real producer is connected.** Until one is, a green run says the harness is sound, not that the coach is.

## Hooks for the engine chat or main chat

1. **Connect a producer** (engine chat). Write `def produce(fx) -> dict` that builds a decision from a fixture using the template planner with the fixture's as-of, gates and library, then `coach_eval.run(cases, produce)`. Needs a planner entry point that takes injected state instead of reading the live DB. Today `workout_planner.py` reads the DB directly, so this is blocked until P2/P3 settle. Do not edit `dashboard.py`, `execution.py` or `autoregulation.py` for it; add a thin adapter beside the planner.
2. **Recorded model responses.** Replace `model_recorded.json` with real recorded responses (synthetic fixtures only, no delivery tools) from the approved workflow. The same test then covers template and model.
3. **Shadow mode flag** (engine chat). P6 requires one versioned coaching mode: `existing`, `shadow`, `enabled`. Nothing implements it yet. Candidate decisions in shadow mode write only to `plan_decision_log` (migration 0140, insert-only).
4. **Rubric records.** Grades are not persisted. If wanted, a small table (migration number: highest is 0140, 0141 is reserved for the engine chat, so the next free is 0142 unless they release it) holds fixture id, version-blind label, scores, hard fails, reviewer.
5. **Release script in CI.** Run `python -m shc.release_check` before `uv run pytest`. It exits 1 on a duplicate migration prefix, a failing fresh or upgrade build, or an unregistered router.

## P5 hooks from `pc-p5-wiring.md` still unwired (checked 2026-12-12)

| Hook | Status |
| --- | --- |
| Register `weekly_review` router | done (`api/main.py`) |
| `execution_features.process()` after each Hevy sync | **not wired**; nothing outside the module calls it, so the table is empty on a live host |
| `p4_candidates` into `coach_questions.create` | **not wired** |
| `ask_budget.can_ask` / `record_ask` / `record_outcome` from `coach_questions` and `measurements.todays_prompt` | **not wired**; the one-a-day cap is not enforced anywhere yet |
| `execution_features.mark_skipped` from any UI | not wired (by design until a UI exists) |
| Mount `<WeeklyReview />`, `sections.ts` row | not done (frontend hold) |
| `plan_decision_log` writer at plan acceptance | not built (engine chat's code) |

Until `process()` runs, the weekly review will read "No delivered prescription has a matched session" on a live host.

## Not checked

- The live highest applied `schema_version` on the iMac (filenames only: highest is 0140).
- Host installation, deployed version and job definitions (`deploy/jobs/README.md`); reported as local only.
- Query counts and latency against a baseline; the 390 and 1440 px passes for Today, Training, Recovery, Lab and the phone path.
- The full backend suite, `pyright` over the whole tree and the frontend `lint`/`tsc` were not run by this session. Only the new files were checked.
