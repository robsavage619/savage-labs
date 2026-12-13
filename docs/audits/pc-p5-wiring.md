# P5 wiring: execution learning (shadow only)

New files only. Nothing here reads into a prompt, a gate or the planner.

| File | Purpose |
| --- | --- |
| `backend/src/shc/db/migrations/0140_execution_learning.sql` | `execution_features`, `plan_decision_log`, `plan_decision_outcomes`, `ask_log`, `ask_optout`, `collection_pilots`, `collection_pilot_active` |
| `backend/src/shc/training/execution_features.py` | state classification, keyed import, history, `p4_candidates` |
| `backend/src/shc/ask_budget.py` | one optional ask a day, cooldown, opt-out, pilot object |
| `backend/src/shc/weekly_review.py` | three sentences, one adjustment or "Continue unchanged" |
| `backend/src/shc/api/routers/weekly_review.py` | `GET /api/training/weekly-review` (read only) |
| `backend/tests/test_execution_learning.py` | 10 tests |
| `frontend/components/weekly-review.tsx`, `.css` | not mounted |

Highest migration before this was 0139. Recheck before merging; the engine chat may take 0141.

## Wired (2026-12-12, `tests/test_p5_wiring.py`, 4 tests)

- **Router** registered in `api/main.py`.
- **After-action import.** `ingest/hevy._process_execution_features()` runs at the end of `_sync_workouts` for the last 14 days. A failure is logged and written to `oauth_state.last_error` under source `execution_features`; the sync still succeeds.
- **P4 trigger.** `coach_questions.queue_p4_questions(conn, today)` queues one `hypertrophy` question per candidate movement (idempotent by fingerprint; skips `ask_optout`). Scheduled daily 05:30 Pacific as job `p4_questions` (`scheduler/jobs.py`); a failure is logged and written to `oauth_state.last_error` (source `p4_questions`). No admin-off switch: the existing jobs have none except `shadow_coach_enabled`.
- **Ask budget.** `measurements.todays_prompt` is gated by read-only `ask_budget.visible()` (hidden once another optional ask is logged today). `measurements.respond` logs the ask and closes it `answered`/`skipped` (best effort, never raises). `coach_questions.answer` logs a `preference_needed` reply as an ask.

## Remaining

1. **`during_set` / `trial_logging_due`** are never passed; nothing yet knows a Hevy session is live.
2. **Dismiss and "do not ask again"** have no caller; `ask_budget.record_outcome(..., do_not_ask_again=True)` needs a UI action.
3. **Coach-question asks are logged at the specialist's reply**, not when Rob sees them, because no surface shows them yet. Move `log_shown` to that surface when it exists.
4. **`mark_skipped`** has no UI.
5. **Mount** `<WeeklyReview />` in Training when the frontend hold lifts; add a `sections.ts` row (`weekly-review`) and move the type and fetch into `lib/api.ts`.
6. **`plan_decision_log` / `plan_decision_outcomes` writer** at plan acceptance: engine chat (`dashboard.py`, `execution.py`).

## Rules the tests enforce

- A revision that never reached Hevy is `not_delivered`, never a decline, and is excluded from every count.
- A delivered plan with no session is `no_session` (unknown), not skipped.
- Fewer than 3 verified opportunities returns `descriptive_only` with n.
- No composite score exists anywhere; the three readings stay separate.
- The weekly review writes nothing, including the ask log.
- Re-running the import leaves the table unchanged.

## Not built

- **Decision log writer.** `plan_decision_log` and `plan_decision_outcomes` exist (insert-only) but nothing writes them: logging a baseline vs candidate decision must happen at plan acceptance, in the engine chat's code, before the outcome exists. Matched-date scoring should reuse `shadow.py` where the target is a forecast; plan-decision scoring needs its own reader.
- Conditioning and body-composition sentences exist only in a Performance Cut (they come from the cut review). Outside a cut they say so.
- No notifications; pilots store `notify_opt_in` false by default and nothing sends.
