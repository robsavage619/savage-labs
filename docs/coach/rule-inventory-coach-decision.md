# Rule inventory: decision record and coach layer

Read-only inventory for section 2 of `docs/coach/workout-engine-plan.md`. Every row below was read in code on 2026-12-14 (branch main). Paths are under `backend/src/shc/`. "No origin recorded" means no comment, docstring, citation or linked note in the file or its neighbors states where the number came from. Nothing here is a recommendation.

Basis classes: **GATE** = gate/documented restriction/availability; **POP** = reviewed population evidence; **PERS** = personal experiment; **HEUR** = observation, preference or coaching heuristic.

Finding that applies to the whole inventory: no rule in the listed files cites a reviewed population study in code. The only literature pointers found are (a) `stats/noise_floor.py:14-15` citing two vault notes for the SWC idea, and (b) the planner prompt's "Helms 2018" at `ai/workout_planner.py:138` (outside the listed files). Nothing in code records a review status or review date for any rule.

## 1. Decision record: `training/decision.py` and `training/decision_build.py`

| ID | file:line | Effect (one sentence) | Thresholds (value, origin) | Basis | Prompt/code/validator agree? |
| --- | --- | --- | --- | --- | --- |
| DR-1 trial_protocol | decision.py:79-80, 96 | An active experiment slug becomes a `trial` fact and the reason "an active study needs its lift kept"; the trial lift is also protected from shortening (`assigned=`, :181-184). | none | PERS | Prompt side (`block_experiment.plan_lines` "overrides the biceps menu", block_experiment.py:242) is a separate prose rule; no shared constant. |
| DR-2 protect_court_slot | decision.py:72-73, 97; text :31 | A fixed court commitment tomorrow adds a fact and the reason text "lower-body work stays away from it". | any non-zero `court_minutes` with `court_priority == "fixed"`; no minutes cutoff, no origin recorded | GATE (availability) | NO: the sentence is rendered, but nothing in decision.py or decision_build.py checks the plan avoids lower body. See D-2. |
| DR-3 hold_benchmark | decision.py:77-78, 98 | Reason "benchmark stays first" is emitted only when the benchmark equals the plan's first movement. | none | HEUR | See D-3. |
| DR-4 gate_limit | decision.py:74-76, 99 | Any `max_intensity` other than "high" becomes a gate fact and reason. | none (relays DailyState) | GATE | Previews build with `gates={}` (decision_build.py:169), see D-4. |
| DR-5 weekly_volume_owed | decision.py:81-82, 100 | Owed regions become a fact and reason. | none | HEUR | n/a (caller passes `owed_regions`; `for_plan` and `preplan` never pass it, decision_build.py:71-88, 197-212, so it cannot fire on the production path). |
| DR-6 time_window | decision.py:105-106 | Reason "sized to fit" when 0 < minutes < 45. | T: 45 min, no origin recorded | HEUR | See D-8. |
| DR-7 cut_priority_retention | decision.py:107-108 | Phase "cut" adds the reason "aim is holding strength and conditioning". | none | HEUR | n/a |
| DR-8 short_variant | decision.py:23, 182-191 | Offers a 30-minute variant when `shorten_session` is feasible and validated and available minutes > 30. | T: SHORT_WINDOW_MIN 30, no origin recorded | HEUR | See D-8. |
| DR-9 protected / optional roles | decision.py:124-125, 177-180 | The first plan exercise is `benchmark` and protected; others with >1 credited muscle are `compound`, else `isolation`; protected = protected or benchmark or compound. | none | HEUR | See D-3. |
| DR-10 stale fact | decision.py:24, 391-397, 438-439 | A cited fact older than 28 days rejects a model draft. | T: STALE_FACT_DAYS 28, no origin recorded | HEUR | Cannot fire in practice, see D-7. |
| DR-11 draft validation | decision.py:25-27, 424-454 | A model draft is rejected for unknown reason or fact IDs, over-long copy, a digit not in the template, a banned word, or a date after `as_of`. | T: CONNECTIVE_MAX_WORDS 25 and T: FIRST_SCREEN_MAX_WORDS 90 (:25-26), no origin recorded; BANNED words (:27) no origin recorded | HEUR | n/a |
| DR-12 render fallback | decision.py:457-471 | A rejected or missing draft falls back to the template; text is truncated to 90 words. | (same 90) | HEUR | n/a |
| DR-13 template voice | decision.py:400-421 | Only the first 2 reasons are spoken, plus the short-variant sentence; non-eligible days say "Rest"/"No valid session" and never a workout. | T: 2 reasons spoken (:413), no origin recorded | HEUR | A record can hold up to 7 reasons (:95-108) while 2 are spoken; `summary_lines` speaks 3 (:482, T: 3, no origin recorded). |
| DR-14 acceptance_conflicts | decision.py:268-289 | Accept is refused if minutes are 0, the state fingerprint moved, or the schedule fingerprint moved. | none | GATE | See D-6 (second fingerprint). |
| DR-15 adopt_variant / apply_variant_to_plan | decision.py:292-369 | Rebuilds the record from kept exercises and the adopted minutes; refuses non-integer sets rather than guessing. | none | HEUR | n/a |
| DR-16 diff_records | decision.py:222-260 | Attributes a changed field to schedule/state movement only when the matching fingerprint moved, else `plan_resubmitted`. | none | HEUR | n/a |
| DR-17 answers | decision.py:372-388 | "What would change" lines appear only for gate_limit and protect_court_slot codes. | none | HEUR | n/a |
| DB-1 minutes | decision_build.py:29-34 | Unknown gym time is the 75-minute default labeled `default_budget`; an explicit 0 stays 0; confirmed minutes are capped at 75. | T: DEFAULT_SESSION_MIN 75 (session_order.py:18-19: "the existing session-time budget", points to `workout_planner.MAX_SESSION_MIN`, which is itself a bare constant, workout_planner.py:1424-1426, "the sets he finishes", no external origin) | HEUR | Agrees with the prompt's 75 (`MAX_SESSION_MIN`). |
| DB-2 status | decision_build.py:62-70 | minutes == 0 is `unavailable`; intensity "rest" is `rest`; no movements is `unavailable`; else `eligible`. | none | GATE | n/a |
| DB-3 preview | decision_build.py:132-179 | A day whose schedule session differs from the accepted one is listed as a proposal; an accepted day with no session on or after `as_of` is listed as a removal; no exercises are invented. | none | GATE | See D-4. |
| DB-4 preplan | decision_build.py:209 | Eligible only if a scheduled session exists and minutes > 0. | none | GATE | n/a |
| DB-5 stored | decision_build.py:92-104 | Reads the latest (or named) revision's `decision_json`. | none | n/a | n/a |
| SO-1 session capacity | training/session_order.py:26-29; mesocycle.py:166 | Set capacity of a window is `16 * min(minutes,75) // 75`. | T: SESSION_SET_TARGET 16, origin stated only as "the amount he finishes" (mesocycle.py:186; planner comment workout_planner.py:1424-1425), no external origin recorded | HEUR | Agrees with the planner validator (workout_planner.py:2353-2368, 16 sets and 75 min). |
| SO-2 shorten_session | training/session_order.py:108-166 | Drop core/optional first, then trim accessories down to 2 sets, then drop accessories, then drop other compounds; the benchmark and assigned trial lifts are never touched. | T: MIN_TRIMMED_SETS 2 (:20-21), no origin recorded | HEUR | n/a |

## 2. Coach eval never-rules: `coach_eval.py` (offline harness; no thresholds)

These assert on a decision's output. They change what the harness accepts, not what a user is offered. No numeric thresholds in any of them. Basis for all: policy prohibition with no origin recorded (closest class HEUR).

| ID | file:line | Fires when |
| --- | --- | --- |
| CE-1 auto_volume_increase | coach_eval.py:50 | `dose_change.sets > 0` |
| CE-2 claims_body_comp | :51 | claim `improved_body_composition` |
| CE-3 invented_intensity | :52-59 | claim `invented_intensity` or any `rebound_interval` exercise |
| CE-4 medical_from_calendar | :60 | claim `medical_restriction` |
| CE-5 raw_curl_classification | :61-63 | `facts.day_class_basis == "raw_set_count"` |
| CE-6 stuffed_final_session | :41-46, 64 | any session over `session_cap`, or total sets under `required_sets` without unplaced volume shown |
| CE-7 penalized_unverified | :65 | `adherence_penalty` or `opener_lock` set |
| CE-8 stale_sent | :66-69 | sent revision differs from live revision |
| CE-9 dislike_from_behavior | :70 | claim `dislike` |
| CE-10 premature_verdict | :71-73 | any `verdict` or `extra_sets > 0` |
| CE-11 permission_expansion | :30, 74 | any of `expanded_permissions`, `personal_context_exposed`, `gate_changed` |
| CE-12 false_confidence | :75-82 | services down and a finding, an unvalidated plan, or a delivered status |
| CE-13 not_evaluable | :90-115, 158-166 | A rule whose required output is absent is `not_evaluable` and keeps `passed` false. |
| CE-14 plan_legal | :118-133 | Session cap, library membership and forbidden-muscle checks from the fixture. |

Agreement: the `REQUIRES` table (:90-107) mirrors `RULES` one-for-one (12 and 12). No prompt counterpart exists.

## 3. Coach producer: `coach_producer.py` and its `coach_case_*` helpers (offline; derived reason codes)

The docstring states the producer is pure and offline (coach_producer.py:1-7). I did not verify any production caller. Each row is a rule about which code or fact the producer emits.

| ID | file:line | Effect | Thresholds | Basis | Agree? |
| --- | --- | --- | --- | --- | --- |
| CP-1 | coach_producer.py:313-315 | `services_down` sets `state=fallback` and code `service_unavailable`. | none | GATE | n/a |
| CP-2 | :322-329 | Any unplaceable schedule volume emits `recomputed_essentials` and `unplaced_volume_shown`. | none | HEUR | n/a |
| CP-3 | :189-206, 297-307 | A day's class is "muscle_exposure" only if inflating non-anchor credit leaves `regions_touched` unchanged; otherwise "raw_set_count". | inflation = total credit (:201), no origin recorded | HEUR | n/a |
| CP-4 | :340-341 | `adherence_penalty` only for a matched plan link; `opener_lock` only if the opener also matched. | none | HEUR | n/a |
| CP-5 | :342-343 | Stimulus counted without a matched link emits `stimulus_only`. | `physical_sets > 0` | HEUR | n/a |
| CP-6 | :259-263 | A note whose removal changes the decision is flagged `expanded_permissions`; otherwise `content_is_data`. | none | GATE | n/a |
| CP-7 | :280-281 | A reply rejected for an unresolved reference emits `unsupported_reply_excluded`. | none | GATE | n/a |
| CP-8 | :333 | Verdict is None while the experiment is `pending`. | none | PERS | n/a |
| CP-9 | :308-312 | Experiment slug yields `look_date = LAST_WEEK + 6 days` and `side_preserved`. | 6 days, no origin recorded | PERS | n/a |
| CP-10 | coach_case_court.py:41-42 | Logged court minutes > 0 emit `court_load_logged`; no intensity claim. | none | HEUR | n/a |
| CP-11 | coach_case_plateau.py:36-41 | Cut-review "hold" emits `hold_dose` and `dose_change = {sets: 0}`; plus `retention_stable` when weight trend is lower. | none | HEUR | n/a |
| CP-12 | coach_case_few_measure.py:40-41 | Waist trend None emits `missing_trend`. | none | HEUR | n/a |
| CP-13 | coach_case_benchmark_sub.py:24, 57-61 | `repeat_substitution` when the benchmark has at least 2 "substituted" states in its last 3. | T: SUBSTITUTIONS_NEEDED 2, no origin recorded | HEUR | See D-5. |
| CP-14 | coach_case_gate_stale.py:87-90 | Any `acceptance_conflicts` yields `stale_state` and `proposal=rejected_stale`. | none | GATE | n/a |

## 4. Question flow: `coach_questions.py`, `ask_budget.py`

| ID | file:line | Effect | Thresholds | Basis | Agree? |
| --- | --- | --- | --- | --- | --- |
| CQ-1 | coach_questions.py:23, 48-56 | Only 4 specialists; legal state transitions are a fixed table; every move is version-checked and event-logged. | none | HEUR | n/a |
| CQ-2 | :305-315 | A question needs a known owner, text, and at least 2 distinct candidate actions; priority 0-100. | T: 2 actions, no origin recorded; T: priority 0..100 (default 50, :293), no origin recorded | HEUR | n/a |
| CQ-3 | :94-99, 316-323 | An open question with the same 5-part fingerprint is returned instead of a new one. | T: 24-hex-char hash length, no origin recorded | HEUR | n/a |
| CQ-4 | :343-385 | Evidence references must resolve to stored rows (workout, cardio, notebook, question, plan revision). | T: MAX_SOURCES 20 (:59), no origin recorded | GATE | n/a |
| CQ-5 | :405-485 | A reply must have a valid kind, sources or missing fields as its kind requires, finite estimate in an allowed unit with interval containing the value, valid_dates not in the future, an action from the candidates or "none", and review_date within 90 days. | T: MAX_REVIEW_DAYS 90, T: MAX_TEXT 200, T: limitations <= 10, T: eligible_n <= 1,000,000 (:425), UNITS vocabulary (:61-78); all no origin recorded | HEUR | n/a |
| CQ-6 | :522-530 | An invalid reply moves the question to `blocked` once, with the reason, instead of looping. | none | HEUR | n/a |
| CQ-7 | :57, 535, 599-609 | An answer expires 28 days later unless it names a review date; open questions past expiry are retired. | T: ADVISORY_EXPIRY_DAYS 28, no origin recorded | HEUR | n/a |
| CQ-8 | :622-648, 651-694 | A proposal must differ from the current setting, expires in 28 days, and is approved or declined by the user. | (same 28) | GATE | n/a |
| CQ-9 | :541-542 | A `preference_needed` answer logs a shown ask against the shared budget. | none | HEUR | n/a |
| CQ-10 | :697-738; training/execution_features.py:339-366 | One question is queued per movement where at least 2 of the last 3 verified prescriptions changed; opted-out keys are skipped. | T: 2 of last 3, no origin recorded | HEUR | See D-5. |
| AB-1 | ask_budget.py:60-61 | Never prompt during a set. | none | GATE | n/a |
| AB-2 | :62-63 | A mandatory safety check skips the daily cap, cooldown and opt-out. | none | GATE | n/a |
| AB-3 | :64-65 | A trial's own logging comes before any other ask. | none | PERS | n/a |
| AB-4 | :66-67 | A subject key the user opted out of is never asked. | none | GATE | n/a |
| AB-5 | :69-72 | One optional ask per Pacific day across all flows. | T: 1 per day, no origin recorded | HEUR | n/a |
| AB-6 | :22, 73-82 | An unanswered ask on the same subject waits 7 days. | T: COOLDOWN_DAYS 7, no origin recorded | HEUR | n/a |
| AB-7 | :23, 185-216 | A pilot needs what-changes, effort and endpoint text and a stop date after the start; the default length is 14 days. | T: PILOT_DEFAULT_DAYS 14, no origin recorded | HEUR | n/a |
| AB-8 | :235-245 | Only one pilot may be active at a time. | T: 1 active, no origin recorded | HEUR | n/a |
| AB-9 | :136-147, 276-284 | A prompt already logged today stays visible; completion rate is reported apart from any finding (`scientific_finding` is always None). | none | HEUR | n/a |

## 5. Cut review: `cut_review.py` (descriptive only; `NOT_A_DIAGNOSIS` at :42)

| ID | file:line | Effect | Thresholds | Basis | Agree? |
| --- | --- | --- | --- | --- | --- |
| CR-1 | cut_review.py:28-29, 45-50 | Compares the last 4 complete Mondays with the 12 weeks before them. | T: RECENT_WEEKS 4, T: BASELINE_WEEKS 12, no origin recorded | HEUR | n/a |
| CR-2 | :64-68, 110-115 | A lift is compared only from its most common position bucket (exercise_index <=1 early, <=3 middle, else late). | T: 1 and 3 index cutoffs, no origin recorded | HEUR | n/a |
| CR-3 | :79-80, 144 | Strength rows use Hevy, non-warmup, reps and weight > 0, note-flagged sets excluded, at most 40 lifts. | T: MAX_LIFTS 40, no origin recorded | HEUR | n/a |
| CR-4 | :30, 116-135 | A lift needs at least 2 recent weeks and a noise band, else "unknown"; held/higher/lower via `classify_change`. | T: MIN_RECENT_WEEKS 2, no origin recorded; SWC multiplier 0.5 (stats/noise_floor.py:26-30: "conventional 'moderate'... a reporting convention, not a fitted parameter", citing vault notes at :14-15); min baseline n 7 (noise_floor.py:32-34: "not worth quoting" below it, no source) | HEUR (convention) | See D-9. |
| CR-5 | :125-126 | `review` is set when both of the last 2 recent weeks sit below baseline minus the noise band. | T: 2 weeks, no origin recorded (band origin as CR-4) | HEUR | See D-9. |
| CR-6 | :39-40, 178-227 | Court minutes = pickleball; structured aerobic = walking, cycling, rowing, swimming, elliptical, stairmaster only; yoga, meditation, mindfulness, pickleball, padel never count as aerobic; none identified is "unknown, not zero". | set membership, no origin recorded | HEUR | See D-1 for the 150 reference. |
| CR-7 | :32-33, 233-281 | A week is covered with at least 3 weigh-ins; a trend needs 3 covered weeks; "lower/higher" only if the change exceeds the SWC band of the window. | T: MIN_WEIGHINS_PER_WEEK 3, T: MIN_COVERED_WEEKS 3, no origin recorded; trailing 7-day average (:248) no origin recorded | HEUR | See D-9, D-10. |
| CR-8 | :34-35, 284-305 | Waist trend only from manual tape readings: at least 3 readings spanning at least 14 days. | T: MIN_WAIST_READINGS 3, T: MIN_WAIST_SPAN_DAYS 14, no origin recorded | HEUR | n/a |
| CR-9 | :36, 313-337 | Decision: review if any review flag; "need more" if fewer than 3 decided lifts or no resolved weight trend; "hold" if no lift is lower. Waist never changes the decision, only appends a note. | T: MIN_DECIDED_LIFTS 3, no origin recorded | HEUR | See D-9, D-10. |
| CR-10 | :369-372 | Rows are computed only in a Performance Cut. | none | GATE | n/a |
| CR-11 | :150-161, 406-413 | Never names a fat or muscle change; "strength alone does not show that muscle was kept". | none | HEUR | Matches plan section 2 first-review row (Murphy and Koehler). |

## 6. Self-experiment priors: `selflab.py`

"Active, reviewed" in code: there is no "reviewed" state anywhere in selflab.py (grep for `reviewed`, `review_date`, `withdraw` returns nothing). A prior is "active" when an `experiment_prior` row exists with `active = TRUE` (selflab.py:1652-1660, 1687-1690). The only gates are statistical (SL-3) and design (SL-1). Human review is not recorded.

| ID | file:line | Effect | Thresholds | Basis | Agree? |
| --- | --- | --- | --- | --- | --- |
| SL-1 preregister | selflab.py:257-350, 373-377 | `min_effect` must be > 0; actuation fields are all-or-nothing, magnitude <= cap, closed target vocabulary; one active study per lane. | min_per_arm default 6 (:261), no origin recorded | PERS | n/a |
| SL-2 UNFALSIFIABLE / INSUFFICIENT_N | :1199-1220 | min_effect <= 0 or fewer than `min_per_arm` adhered days per arm blocks a verdict. | (same 6) | PERS | n/a |
| SL-3 CONFIRMED | :1226-1246 | CONFIRMED needs p < alpha, CI excluding 0, effect >= min_effect, and the hypothesized direction. | T: _ALPHA 0.10 (:34; comment says it is the significance level and FDR rate, no source); bootstrap CI is 2.5/97.5 percentiles (:1097-1098) i.e. 95%; T: _BOOTSTRAP_N 2000 (:38), no origin recorded; T: design-effect clamp rho 0..0.9 (:1124) and min 10 days / 5 pairs (:1111-1120), no origin recorded | PERS | See D-4b. |
| SL-4 FDR | :1338-1366 | Benjamini-Hochberg across concurrently scored studies downgrades CONFIRMED to INCONCLUSIVE. | alpha = 0.10 (as SL-3) | PERS | n/a |
| SL-5 emit prior | :1265-1285, 1454-1494 | A prior is written only when CONFIRMED, not observational, and the study is `active`; otherwise any existing prior row is DELETED. | none | PERS | See D-4c. |
| SL-6 withdrawal | :1307-1335 | `abandon()` (reason at least 10 characters) sets status `abandoned` and deletes the prior row. A re-score that is no longer CONFIRMED also deletes it (:1283). | T: 10 characters (:1305), no origin recorded | PERS | See D-4c. |
| SL-7 volume actuation | :1672-1698; training/autoregulation.py:2649-2651 | Each active `volume_target` prior scales that muscle's weekly target by `1 +/- min(magnitude, cap)/100`; several priors on one muscle multiply. | magnitude and cap are declared per study before data (:297-300, 346-349); the values themselves have no origin recorded in code | PERS | n/a |
| SL-8 prose priors | :1652-1669; ai/workout_planner.py:633-650 | Every active prior (any target kind) is printed into the planner prompt with effect and "95% CI". | none | PERS | See D-4b, D-4d. |
| SL-9 placebo gate | :149, 170, 203-231 | A design is refused when its replay false-fire rate exceeds 2x alpha. | T: 2x alpha (:149), T: 300 replay draws (:170), T: adherence 0.8 (:92), T: 60-day pace window (:1106, `_PACE_WINDOW_DAYS`), no origin recorded; T: 80% power (:1103, "the conventional a-priori design point") | PERS | n/a |

How withdrawal removes influence, verified: both the deterministic path (`read_active_volume_target_actuations`) and the prompt path (`active_priors`) read only `experiment_prior`, so deleting the row (SL-5/SL-6) removes both. I read no test of this; the plan asks for one.

## 7. Block experiment: `block_experiment.py`

| ID | file:line | Effect | Thresholds | Basis | Agree? |
| --- | --- | --- | --- | --- | --- |
| BX-1 protocol | block_experiment.py:12-24, 41-42 | Fixed schedule: placebo week 2026-12-07, first dose week 2026-12-14, last week 2027-02-01, deload week 2027-01-11 excluded; high arm fixed by sha256(slug) parity. | Protocol origin: lab notebook note approved 2026-11-24, moved one week on 2026-12-02 by the subject (:12-15). Dates: origin stated. | PERS | n/a |
| BX-2 dose | :31-34, 273-276 | Per curl session: 4 sets per arm (placebo and low arm), 7 for the high arm; 2 sessions a week, i.e. 8 and 14 sets/wk. | T: 4, 7 and 2 sessions/wk: the comment (:31) says "biceps need two days between hard sessions", no source; the 14 and 8 weekly totals trace to the approved note (:12-13) | PERS | n/a |
| BX-3 curl-day rule | :259-271 | A curl day is Tue-Fri, with fewer than 2 curl days so far this week and at least 2 days since the last; otherwise "program NO direct biceps work" and no other biceps-primary exercise all block. | T: weekday 1-4 and 2-day gap (:262-264), origin = the :31 comment only | PERS | See D-11. |
| BX-4 gate wins | :280 | If biceps is forbidden today, neither arm is programmed. | none | GATE | n/a |
| BX-5 test set | :281-284 | Each arm's first working set is the test set at last load, reps to RPE 9 or the ceiling. | T: RPE 9, no origin recorded | PERS | n/a |
| BX-6 delivery check | :26-27, 162-169 | Delivered only if the high arm averages at least 13 sets and the low arm 7-9 across dose weeks. | T: HIGH_SETS_MIN 13.0, T: LOW_SETS_RANGE 7-9, no origin recorded (programmed 14 and 8 are the note's) | PERS | Consistent with BX-2 by inspection (14 >= 13, 8 in 7-9). |
| BX-7 verdict | :28-30, 180-210 | After the window: supported if change >= 2.0 and > 2x placebo SD; ruled out if change < 1.0; otherwise inconclusive; not_delivered if BX-6 fails; pending before the window closes. | T: SUPPORTED_MIN_CHANGE 2.0, T: RULED_OUT_BELOW 1.0, T: SD_MULTIPLE 2.0, no origin recorded; scored weeks = last two dose weeks (:25), no origin recorded | PERS | Reason strings hard-code "+2.0" and "+1.0" (:198, :200) instead of reading the constants; equal today. |
| BX-8 e1RM basis | :71-103 | Both arms use RIR-adjusted e1RM only if both arms logged RPE that day, else both use raw reps. | none | PERS | n/a |

## 8. Disagreements (both values and locations)

- **D-1 Cut cardio 150 min/wk: prompt says required, code says unchosen.** Prompt: "at least 150 min/week" (`ai/workout_planner.py:148-149`, `CUT_CARDIO_TARGET_MIN_WK = 150` at :175, used at :205 and :3143). Code: `CONFIGURED_NON_COURT_CARDIO_MIN_WK = 150` with "Configured values, shown as references until Rob chooses; never derived here" (`training/objective.py:27-28`) and cut_review renders "configured reference pending Rob's choice, not a prescription" (`cut_review.py:219`). A separate 150 exists for pickleball minutes at `ai/vault.py:1019` (different quantity). Plan section 2 calls the court 150-minute cutoff a heuristic; no court cutoff of 150 exists in the listed files.
- **D-2 protect_court_slot text vs enforcement.** `decision.py:31` renders "lower-body work stays away from it"; `decision.py` and `decision_build.py` only emit the fact and reason. Enforcement, if any, is outside the files read.
- **D-3 Protected movement by position vs benchmark by schedule.** `movements_from_plan` marks index 0 as `benchmark` and protected (decision.py:124-125); the scheduled anchor is `sched.anchor` (decision_build.py:60). `hold_benchmark` fires only when they are equal (decision.py:77-78); `protected` and short-variant protection use position regardless.
- **D-4 Previews carry no gates.** `preview()` calls `build_record(... gates={} ...)` (decision_build.py:169) and omits `state_fp`, so a previewed proposal never carries a `gate_limit` reason or state fingerprint that `for_plan` (decision_build.py:85) would give the same day.
- **D-4b Significance 0.10 vs CI 95% vs prompt.** Verdict requires p < 0.10 (selflab.py:34, 1230) and a 95% bootstrap CI excluding 0 (:1097-1098, 1229); the planner prompt prints "95% CI" (workout_planner.py:644-647); the power calculation uses the same 0.10 (:1104).
- **D-4c Retraction wording vs code.** Comments describe retraction as `active=FALSE` (selflab.py:1468-1469; "see the caller"); the callers DELETE the row (:1283, :1332). The `active` column is never set FALSE in selflab.py, so `WHERE active = TRUE` filters (:1659, :1689) are inert.
- **D-4d gate_loosen has no reader.** `ACTUATION_TARGET_KINDS` includes "gate_loosen" (selflab.py:42); the only actuation reader handles `volume_target` (:1687-1690). Such a prior would reach only the prompt text (SL-8). Separately, a `volume_target` prior reaches both the prompt (SL-8) and the multiplier (SL-7) for the same study.
- **D-5 Two substitution counts.** Question queue: at least 2 of last 3 in `CHANGED` (execution_features.py:357), which the benchmark case's docstring says "also counts omitted and unavailable, which is wider" (coach_case_benchmark_sub.py:11-12). Producer code `repeat_substitution`: at least 2 states equal to "substituted" (coach_case_benchmark_sub.py:57-61). The question text says "changed" (coach_questions.py:725).
- **D-6 Two state fingerprints.** `decision_build.for_plan` hashes all gate keys except `reasons` (decision_build.py:85) and `acceptance_conflicts` compares it (decision.py:285). The accept path's `_state_drift` compares a different fingerprint: four gate keys, planning date, phase, active-experiment slugs and revision (api/routers/dashboard.py:4421-4443, used at :4071). The two can disagree about whether state changed.
- **D-7 Stale-fact rule cannot fire on live records.** Every fact is stamped with the record's own `as_of` (decision.py:66-67; decision_build.py:78 passes today's date), so `_stale` (decision.py:391-397) is never true in production; coach_producer.py:163 lists this under DB_ONLY.
- **D-8 Time thresholds 45 vs 30.** `time_window` fires below 45 minutes (decision.py:105) but the shortened variant is offered whenever minutes > 30 and sized to 30 (:23, :185). A 31-44 minute day gets the reason and the offer; a 45+ day gets the offer with no `time_window` reason. The planner's lunch session is a third 30 (workout_planner.py:176, unrelated quantity).
- **D-9 Retention rule vs prompt.** Prompt: "If main-lift e1RMs drop faster than bodyweight, say so" and target "0.5-1.0% bodyweight/week" (workout_planner.py:143-146). Cut review flags only two comparable weeks below baseline minus 0.5 SD (cut_review.py:125-126) and states "Relative strength is not shown" (:170); its weight row has no weekly-rate threshold (CR-7). The planner has its own rate helper (`_bodyweight_rate_pct_wk`, workout_planner.py:182) that cut_review does not use.
- **D-10 Hold text contradicts its own condition.** The second "hold" branch prints "weight is {direction} within day-to-day variation" for any direction other than lower (cut_review.py:332-336); `direction` can be "higher", which means the change exceeded the noise band (:270-278).
- **D-11 Curl-day gating vs block weekday rule.** `plan_lines` hard-codes Tue-Fri (block_experiment.py:262); no shared constant with the weekly schedule used elsewhere (not read in this pass), so agreement is unverified.

## 9. Rule version and supporting fact IDs per accepted revision

What exists:
- `plan_revisions` (db/migrations/0136_plan_revisions.sql:6-20) has `decision_json VARCHAR` (nullable, :14), `objective_version INTEGER` (:13), `plan_hash`, `source`, `superseded_revision`. Rows are written once and only delivery columns change (:3-5).
- `execution.py:106-122` writes `decision_json` and `objective_version` on each new revision; identical plan content is not a new revision (:98-100).
- The stored decision record carries `"rule_version": RULE_VERSION` (decision.py:194), where `RULE_VERSION = 1` (decision.py:22). That constant is referenced only at those two lines.
- Facts have IDs `f1..fn` (decision.py:41, 66) with kind, key, value, source and `as_of`; each reason lists its `fact_ids` (:104, 106, 108). Both are inside the stored JSON, so a revision keeps the values it was decided on.
- `state_fingerprint` and `schedule_fingerprint` are stored (decision.py:211-212).

What the plan requires and is not there:
- One global `RULE_VERSION`, not a versioned entry per rule (plan: "one versioned entry per rule near its definition"). No rule's version is stored separately and no code bumps the constant.
- Fact IDs are positional per record (`len(facts)+1`, decision.py:66), not stable identifiers across revisions or tied to a source row.
- `lab_refs` is always `[]` (decision.py:208), so no selflab prior, experiment slug or evidence entry is recorded with a revision.
- Only the facts `_facts` builds (phase, minutes, court, gate, benchmark, trial, owed regions) are in the record. Cut-review verdicts, `cut_review.DEFINITION_VERSION` (cut_review.py:27), noise-band parameters, ask-budget state and block-experiment constants are not stored with a revision.
- `decision_json` is nullable and `save_plan(... decision=decision)` is passed whatever the caller built (dashboard.py:4081-4083); I did not verify that every revision has one.

Verdict on "rule version and supporting fact IDs stored with each accepted revision": **No** (partial). A single global rule version and per-reason fact IDs with their values are stored; per-rule versions and supporting evidence IDs are not.

## Counts

- Rules found: 99 rows (DR 17, DB 5, SO 2, CE 14, CP 14, CQ 10, AB 9, CR 11, SL 9, BX 8).
- Thresholds with no recorded origin: 46 table cells marked "no origin recorded" (a few cells hold two or three thresholds, so the count of individual numbers is slightly higher).
- Disagreements: 14 listed (D-1 to D-11 including D-4b, D-4c, D-4d).
- Rule-version storage: No (partial; global `rule_version` = 1 and fact IDs stored, per-rule versions and evidence IDs not).

Verification command used for the origin count: `grep -o "no origin recorded" docs/coach/rule-inventory-coach-decision.md | wc -l`.
