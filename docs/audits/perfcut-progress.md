# Performance Cut: progress (critical path section: P0, P1a, P1b)

Untracked working note. Brief: Savage-Labs-Performance-Cut-Sonnet-5.5.md. Nothing here is committed, pushed or deployed.

## P0: baseline and one objective

Base: local main `a4a2790`+ (origin/main same, ahead 0 at preflight, fetch clean). Release state: **repo-only, uncommitted**. Live iMac API answered 200 on `/training/phase`, `/state/today`, `/research/coverage`, `/lab/lanes`, `/research/team`, `/model`, `/freshness` (GET only; no sync, generation or push). Live `/training/phase` returns `{"phase":"cut"}` with no label, so the live host is on the old shape.

### Files
- `backend/src/shc/training/objective.py` (new, pure): `objective_summary`, `objective_lines`, `pacific_today`. `cut` displays as "Performance Cut"; no third phase. Cut priorities in order: safety/protocol, retention of lifts and conditioning, discretionary hypertrophy. The 150 min non-court cardio is shown as a configured reference pending Rob's choice, `suggested` is empty, and the success note says strength alone does not show muscle was kept.
- `training/autoregulation.py`: `load_training_phase_state` (`stored` vs `default`, never switches on scarce data), `current_objective(conn)`, and `planning_date` threaded through `weekly_prescription`, `_weekly_deload_context`/`weekly_deload_status`, `_detrained_muscles`, `_recent_soreness`, `_protein_gate`, `_effort_overreach`, `_muscle_performance`, `_muscle_rpe_headroom`, `_weekly_capacity`, `_rotation_tenure`, `_progress_info`, `evidence_menu`, `observed_split`, `remaining_split`. Every `CURRENT_DATE`/`date.today()` on that path now reads the one date. `_protein_gate` and `_recent_soreness` gained an upper bound (`date <= planning_date`), so a past planning date cannot read later check-ins and tomorrow's check-in is not read as available.
- `ai/workout_planner.py`: `build_training_context` uses Pacific today and passes `planning_date` to `weekly_prescription`; `validate_plan` passes `session_date`; `## MISSION + GOALS` now opens with the shared OBJECTIVE block. The existing build goal prose is byte-identical (sha1 pinned in a test); the cut prose is unchanged too (existing test still asserts "lose midsection fat" / "150 min/week").
- `ai/briefing.py`: `build_daily_context` opens with the same OBJECTIVE block.
- `api/routers/report.py`: goal paragraph split out of `_PROMPT` (`_PROMPT` itself is unchanged in content for build). `GET /daily/report/prompt` now renders by stored phase via `render_prompt` and returns `objective` additively; cut no longer tells the model the primary objective is hypertrophy.
- `api/routers/dashboard.py`: `GET /training/phase` adds `label`, `phase_source`, `objective` (old `phase` key kept).
- `tests/test_training_phase.py`: +11 tests (characterization hash, phase source, objective shape, one-objective-every-surface, endpoints agree, context states phase once, Pacific midnight and both DST edges, Sunday to Monday rollover (`days_left` 1 vs 5, week_start), fall-back Sunday, default is host today, no look-ahead windows).

### Verification (fresh)
- Mirror `mirror_pc_p0` (symlinked src, copied tests/pyproject): `test_training_phase, test_autoregulation, test_report_prompt, test_validate_plan, test_engine_invariants, test_session_design, test_gates, test_plan_execution, test_loadable, test_rep_out, test_plan_quality` = 488 passed; plus `test_block_experiment, test_compute_daily_state, test_equipment_unavailable, test_exercise_selection, test_glute_abductor_credit, test_prior_actuation` = 79 passed.
- ruff format clean on every touched file except `dashboard.py` (baseline file is unformatted; I did not reformat it, one hunk only). ruff check: no new findings (autoregulation 14, workout_planner, briefing, dashboard match their baselines). pyright: 33 errors, all on untouched lines (dashboard 1115-5224, workout_planner 1132, test line 85); none in new code.

### Consumer map (callers of the changed functions)
- `weekly_prescription`: `training/mesocycle.py:993` and `api/routers/training.py:670` (cached, no date, host today), `workout_planner` (context, `validate_plan`). The first two still use host today; they serve the current-day view, so they are unchanged on purpose.
- `load_training_phase` (untouched signature): `research.py` goal weights and brief, planner goal/cut-tracking/mandate lines, `GET /training/phase`.
- Phase now agrees across: workout context, briefing, report prompt, `/training/phase`, research brief (existing). UI: `frontend/lib/api.ts` types `trainingPhase` as `{phase}`; the added `label` is additive and not yet rendered (frontend is another chat's area).

### Findings and limits
- The personal `shc-workout` skill is stale for a cut: its "Primary goal: build muscle (hypertrophy)" section contradicts the stored phase (`cut`). It is not court-first as the brief guessed; it is hypertrophy-first. Proposed replacement (text only, not applied):

  > ## Primary goal: read the OBJECTIVE block
  > The first lines under MISSION + GOALS in `/api/workout/context` state the stored phase and its ordered priorities. In a Performance Cut: safety gates and protocols first, then hold absolute strength and aerobic and court capability during gradual fat loss, then discretionary hypertrophy. Stable lifts while weight falls is success; never claim muscle was kept from strength alone. In Build the existing per-muscle volume goal applies. Pickleball stays logged load only.

- Host-only `coach.md` and specialist role files were not verified from the laptop; `deploy/jobs/generate.md` reads the context text, which now carries the OBJECTIVE block, but any hardcoded goal in host `coach.md` is unchecked.
- The planner's cut-phase 150-minute add-on and "deficit too deep" wording are unchanged (P2 shadow work); the 150 is now also labeled a configured reference in the OBJECTIVE block, so the two statements coexist until P2.
- Not covered: `compute_daily_state` already takes `planning_date`; `_workout_logged_today` and the retrospective/adherence jobs still use host date. Unthreaded `date.today()` outside the prescription path remain in `mesocycle.py` and `metrics.py`.
- Next: P1a (executed work, plan revisions, exposure vector) and P1b (final prescription check).

## P1a — plan revisions, opener, exposure vector (done, uncommitted)

Files: `db/migrations/0136_plan_revisions.sql` (new), `training/execution.py` (new), `training/session_design.py` (`executed_days`, `_last_logged`, region logic), `ai/workout_planner.py` (`save_plan` appends a revision in the same write transaction, returns it), `api/routers/dashboard.py` (`DELETE /workout/plan` also deletes revisions), `tests/test_execution.py` (new), `tests/test_session_design.py` (plans now stored pre-session with real Hevy sets and `exercise_index`).

- Revisions are append-only, hash-idempotent, never backdated. Legacy plan rows with no revisions are read at their `created_at` (`legacy_revision`).
- Link: one Hevy session per Pacific date (two sessions, non-Hevy, mismatch under 50% movement overlap → no link, reason reported); last revision accepted before start is matched.
- Opener by `exercise_index`; missing or tied order → unknown. Statuses: matched / performed_later / substituted / skipped / unknown. Only a pre-start plan whose first movement is also the first performed locks an anchor. A post-start plan still advances the rotation (existing semantics) but never locks.
- Exposure vector per muscle: physical sets, primary and secondary credit (engine's side-aware credit, applied once), mean RPE, last touch. Region touched = at least 2 primary-credited sets on anchor muscles; seven lower + paired curls + rear delts → lower only; arms only → no region; full body → both.
- Shadow/live: live for rotation and region reads (replaces raw majority); no production writes beyond the new table.
- Limits: `REGION_TOUCH_SETS=2` is a conservative default, not fitted. Approved-substitution ledger does not exist (`approved_substitution` is null). `research_coverage.audit_sessions` still uses its own rule; only its alias and date helpers are shared. Existing locks persisting to block end rely on the held-anchor logic already in session_design, unchanged.

## P1b — final-plan validation, delivery, plan status (done, uncommitted)

Files: `api/routers/dashboard.py` (submit path, `_resnap_within_asked`, `_final_plan_refusal`, `_state_drift`, `_with_execution`), `training/loadable.py` (`snap_within`), `training/execution.py` (`plan_status`, `set_delivery`, `latest_delivery`), `tests/test_plan_final_validation.py` (new).

- After snap and rep-outs the final plan is re-validated on a deep copy with the same inputs. If an upward snap crossed a ceiling, each such load is re-snapped to the closest notch not above the approved ask (ties down) and re-validated; still failing → 409 (gate) or 422 (shape) naming the snaps, nothing stored.
- Stale-state recheck just before save: max_intensity, deload_required, forbid groups/muscles recomputed; drift → 409 listing the fields (one regeneration is the client's call; no server-side loop).
- Delivery: `saved_locally` → `sending` → `delivered` / `delivery_failed` on the revision, identity `date:hash16`. Push failure no longer 500s after a save; response status is `saved_delivery_failed` with the error. A duplicate submit of an already-delivered identical plan skips the second push.
- Response and served plan carry `plan_status` ∈ prior_date, provisional, executed, validated_today, sending, delivery_failed, plus `plan_date`, `revision`, `delivery`.
- Limits: remote verification before resend is not implemented (no Hevy read path); `push_routine` overwrites the existing routine in place, which is what makes resend safe. Rest/no-eligible-region never implicitly allows lifting was not changed (no code path found that does). No autonomous caller of submit passes `override_reason` (grepped); no extra guard added. Atomicity: plan row and revision share one write transaction; the Hevy payload is the same `plan_with_meta` that was stored.
- Verification: 1741 passed, 1 skipped (mirror run: training_phase, autoregulation, session_design, execution, plan_final_validation, gates, plan_*, loadable, rep_out, validate_plan, report, invariants, adherence, deload, override, clinical, experiment, medication). Ruff/pyright: touched files clean except baseline findings (workout_planner has 14 baseline E402s; my objective import follows that convention).

## Review fixes (P0/P1), uncommitted

HIGH: `active_mesocycle(conn, today)` / `_build_state(today=)` count the meso week as of the planning date (mesocycle.py), `_weekly_deload_context` resolves the date first (autoregulation.py), `compute_daily_state` passes `effective` to `weekly_deload_status` (metrics.py), `mesocycle_context_block` / `_maintenance_delivery_block` take `planning_date`. MEDIUM: Pacific dates in workout_planner (context, prior plan, soreness, per-hand check, save/load defaults), dashboard (submit, delete, workout_next, drift), `prescription_context_block(planning_date=)`; `_decision_fingerprint` binds planning_date, gates, phase, active trials and revision. LOW: exposure counts bodyweight sets, side rows are halves of one physical set, unmapped lifts are ignored (debug log); arms-only day is an explicit no-region default; snap comment rewritten. Plan POST consumers: none test `status == "ok"` (frontend `workoutSubmit` returns the JSON untouched; shc-workout skill and `deploy/jobs/generate.md` check HTTP codes only). Pre-existing, not fixed: retry delivery, `push_routine` title date, tomorrow's plan overwriting today's routine.

## P2 steps 1-8 — schedule decision (shadow, uncommitted)

Files: `backend/src/shc/training_schedule.py` (new; pure `decide(Inputs)`, `build`, `with_schedule`), `api/routers/availability.py` (GET and PUT fill `schedule`, `schedule_status` is `shadow` or `error: ...`), `tests/test_training_schedule.py` (17 tests). Per-day output carries slot kind (confirmed / likely / none / unavailable), session (key, region, focus, optional, minutes and source, set capacity, standard vs shortened variant with `variant_validated`), reasons, court fields, provisional flag; plus alternatives (confirmed-only winner when it differs), unplaceable, constraints, recovery option. Capacity reuses `SESSION_SET_TARGET` scaled by the 75-minute session budget. Not built: strength-retention and conditioning bullets, step-7 intra-session ordering, trial-protocol blocking (no trial constraints are modeled; the first rank key is held benchmark anchors only), real-DB comparison of old vs new schedule on identical inputs. No writes, no Hevy, no gate change.

## P2 gaps and P3 (backend, shadow; nothing committed)

Built:
- `training/session_order.py`: step-7 movement order (held benchmark, time-sensitive, compounds, priority isolations only if they cannot pre-fatigue a later protected lift, accessories, core/optional last), `validate_order`, and `shorten_session` (drops droppable work first, then trims and drops lowest-priority accessories, never the benchmark or an assigned trial lift; reports `validated` and `infeasible` instead of inventing a workout). `session_sets` moved here; `training_schedule` imports it.
- Trial-protocol blocking: `training_schedule.decide` takes `trial_holds` from active per-session experiments and emits `protocol_alerts` (needed 2x/week vs scheduled). The trial is never edited. Ranking puts protocol misses first.
- `training/retention.py` (shadow only): `trailing_exposure` (72 h and 7 d per muscle, distributed-volume flag), `cut_progression_shadow` (which automatic additions a cut would hold; build unchanged; unknown performance listed as unknown), `aerobic_proposal` (two easy low-impact slots in a low-court week, optional third, nothing in a fixed-court week).
- P3: `training/decision.py` (record from code: facts with ids, reasons citing fact ids, protected/optional, validated short variant, unknowns, fingerprints; template renderer under 90 words; `validate_draft` rejects unknown reason or fact ids, invented numbers, certainty claims, future dates, stale facts, partial drafts), `training/decision_build.py` (`for_plan`, `preplan`, `stored`, `preview`), `api/routers/decisions.py` (`GET /api/training/decisions/{date}?revision=`, `GET /api/training/preview?date=`, read-only, changed sessions only, labeled proposal).
- Wiring: plan submit stores the record on `plan_revisions.decision_json` and returns `decision` / `decision_error` additively; planner context carries a short summary; briefing and report prompt endpoint read the stored decision. No migration needed (0141 unused).

Not built / limits:
- Strength benchmark ledger and the conditioning/health ledgers already exist read-only in `cut_review.py`; this pass did not duplicate them. `cut_progression_shadow` and `trailing_exposure` are not yet called from the planner or any endpoint (shadow modules, tested only).
- No LLM call is made anywhere; the coach contract is enforced by `validate_draft` for whoever supplies a draft.
- `for_plan` roles come from muscle credit counts, not a curated role table; the first exercise is treated as the benchmark.
