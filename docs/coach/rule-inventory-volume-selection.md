# Rule inventory: volume, selection, load (read-only, 2026-12-14)

Scope: `backend/src/shc/training/` (volume, mesocycle, session_design, session_order, load_mechanics, autoregulation incl. exercise menus and evidence_menu, prescriptor, self_learning, loadable, retention, execution) and `backend/src/shc/ai/workout_planner.py` (validators, prompt text). Also `block_experiment.py` and the landmark/tier migrations.

Not inventoried: `metrics.py` gates beyond the constants cited here, `exercise_classifier` muscle mapping, the full migration seed data of `exercise_science` rows (per-row rep windows and citations live in migrations 0057-0060 and 0064).

Columns. Basis: G = gate / documented restriction, P = reviewed population evidence, E = personal experiment or Rob's own stated choice, H = heuristic. "Origin" is what the code or migration says; `no origin recorded` means no citation or rationale was found at the cited line. Prompt: Y = the planner prompt text states the same rule, N = not stated. Agree: Y / N / n.a.

## Volume and landmarks

| id | file:line | effect | thresholds (value; origin) | basis | prompt | agree |
|---|---|---|---|---|---|---|
| secondary-credit | volume.py:50-51 | Every secondary muscle counts 1.0 per set toward volume | 1.0; vault `helms-2018-qsg-program-building.md`, `helms-2018-lv2-volume-intensity-frequency.md` (comment L38-55), adopted 2026-08-20 | P | Y (autoregulation.py:3043-3050 says 1.0 while printing the stored 0.5/0.3) | Y (documented) |
| stimulating-rep-window | volume.py:62-63 | Sets outside 5-30 reps do not count as stimulating | 5, 30; "panel review M1" only, no citation id | H | N | n.a. |
| stimulating-rpe | volume.py:88-89 | RPE below 6.0 does not count (gate noted inert) | 6.0; Hevy RPE picker floor, "RIR <= 4" | G | Y (workout_planner prompt "below RPE 6 the set stops counting") | Y |
| direct-set-def | mesocycle.py:123 | Direct sets exclude the gluteus_medius region | n.a.; `schoenfeld-2021-ch8-program-design.md` | P | N | n.a. |
| weekly-direct-budget | mesocycle.py:154-165 | Per-muscle weekly direct-set budget | chest 10, biceps 8, side_delts 4, rear_delts 2, front_delts 2, glutes 6, abs 4, lats 3, mid_back 3, hamstrings 3; Rob's allocation 2026-11-01, edited 2026-12-03 | E | Y (rendered via mesocycle.py:186 block) | Y |
| session-set-target | mesocycle.py:166; workout_planner.py:2349-2369 | Hard cap of working sets per session | 16; "the sets he finishes" (about 13 logged vs 20 planned), no citation | E | Y (mesocycle.py:186 "at most 16"; autoregulation.py:3048 says "fits ~20 sets") | N (see D12b) |
| landmark-seed | migrations/0040 | Seeds MEV/MAV/MRV per muscle | chest 10/16/22, front_delts 6/12/18, side_delts 8/16/22, rear_delts 8/16/22, triceps 6/12/18, biceps 8/14/20, forearms 4/8/12, lats 10/16/20, mid_back 8/14/22, traps 4/8/16, lower_back 4/8/12, quads 8/14/20, hamstrings 6/12/18, glutes 6/12/16, adductors 4/8/12, calves 8/14/20, abs 6/12/20; "Renaissance Periodization norms (Israetel)" | P | Y (via menu text) | Y |
| mv-and-tier | migrations/0078, 0087, 0107 | MV = 2; maintain tier for all but biceps/glutes/chest/lats/quads; later lats to maintain/abs grow; abs maintain mv 4, lats/mid_back/hamstrings mv 3 | 2 ("top of vault's 1-2 range", `volume-landmarks-mev-mav-mrv.md`); 4, 3 by Rob 2026-11-01 | P (2), E (3, 4) | N | n.a. |
| mv-clamp | mesocycle.py:440-442 | MV clamped to at most MEV | n.a. | H | N | n.a. |
| maintenance-lookback | mesocycle.py:115 | Weeks examined for maintenance delivery | 4; no origin recorded | H | N | n.a. |
| undertrained-fit-guard | mesocycle.py:486 | A fitted MRV at or below half the population MRV is floored to population landmarks | 0.5; no origin recorded | H | N | n.a. |
| landmark-fit | self_learning.py:30-36, 137, 147-148, 194 | Personal MEV = P20, MRV = P80 of productive weeks; MRV floored at population | min weeks 10, min spread 4, min bin samples 3, bin width 2, productive perf >= 3.0, P20/P80, floor at population MRV; no origin recorded for any (floor-only rule is ENGINE_INVARIANTS #6) | H | N | n.a. |
| mv-direct-floor | autoregulation.py:209 | Direct-work floor in MV sets | 1.0; "CHOSEN, NOT VAULT-STATED", bottom of 1-2 range in `volume-landmarks-mev-mav-mrv.md` | H | N | n.a. |
| weekly-add-cut | autoregulation.py:106-107 | Max weekly set add / cut | 2, 4; "panel review M10", "RP accumulation +1-2/wk" | H | Y (planner prompt L978 "+2 sets/wk") | N (D5) |
| ramp-step | autoregulation.py:667 | Emphasis ramp +2, others +1 | 2, 1; no origin recorded | H | N | n.a. |
| emphasis-floor | autoregulation.py:660 | Emphasis grow floor = MEV + (MAV-MEV)//2 | n.a.; "panel review M3" | H | N | n.a. |
| emphasis-set | autoregulation.py:69 | Default emphasis muscles biceps, glutes | n.a.; default prior (Rob 2026-12-03 shoulders+biceps emphasis noted in memory, not in this line) | E | N | n.a. |
| regress-underrecover | autoregulation.py:690, 702 | Regressing: target = max(floor, cur-2); under-recovered: cur-1 | 2, 1; no origin recorded | H | N | n.a. |
| progressing-add | autoregulation.py:788-798 | perf >= 4 gets add floor +1 at any confidence (invariant 2) | 4, 1; ENGINE_INVARIANTS #2 | H | N | n.a. |
| confidence-bars | autoregulation.py:84, 89, 94 | Full confidence, large-add bar, accuracy hedge | 0.30 (calibrated from size_factor(10 wk), 2026-06-27), 0.22, 0.55; the latter two no origin recorded | H | N | n.a. |
| size-factor-anchors | self_learning.py:1048-1057 | Confidence ramp by scored weeks | (0,0),(6,.20),(10,.30),(30,.50),(60,.65),(120,.75),(300,.85),(600,.90); no origin recorded | H | N | n.a. |
| soreness-block | autoregulation.py:101 | Soreness at or above value blocks adds | 2.0; no origin recorded | H | N | n.a. |
| deload-muscle-threshold | autoregulation.py:226; self_learning.py:1638-1642 | Regressing-muscle count that triggers a deload; fit clamp | 3 (default), clamp 2-4, min events 4; ENGINE_INVARIANTS #22 notes the vault supports a signal-count trigger, not these numbers | H | N | n.a. |
| deload-volume | autoregulation.py:645-646 | Deload floor = round(mev*0.4); target about half | 0.4 ("RP: deloads typically 30-50% of MEV"), 0.5 | P / H | Y (prompt "volume is halved toward MEV", autoregulation.py:2982) | Y |
| phase-ceiling | autoregulation.py:510 | Cut phase uses MAV ceiling instead of MRV | n.a.; Helms 2018 QSG "Training During a Caloric Deficit" | P | N | n.a. |
| leg-hold | autoregulation.py:576 | Conditioning ACWR above threshold holds leg volume | 1.5 default; ENGINE_INVARIANTS #7 | H | N | n.a. |
| protein-gate | autoregulation.py:2176, 2206 | Under 80% of target on at least 4 of 7 days holds adds | 80%, 4 of 7, 1 g/lb ("RP/sports-science standard") | H (target P) | Y (prompt block L3216-3229) | Y |
| rpe-drift | autoregulation.py:2229-2250 | Drift damper and headroom | min magnitude 0.8, damper 1 - min(mean/3, 0.5), headroom 0.75; no origin recorded | H | N | n.a. |
| rpe-echo-overreach | autoregulation.py:2282-2287 | RPE-echo and overreach detectors | 20 sets, 0.8 share, +0.5 rise, floor 8.0; no origin recorded | H | N | n.a. |
| capacity-lookback | autoregulation.py:2425, 2507 | Weekly capacity median over 10 weeks; credit ratio clamp 1.0-3.0 | 10, 1.0-3.0; no origin recorded | H | Y (over-budget block L2998-3015) | Y |
| personalize-min | autoregulation.py:1806 | Weeks before personal bands are used | 10; no origin recorded | H | N | n.a. |
| per-session-muscle-cap | autoregulation.py:1872, 3144 | Per-muscle sets per session in the recommended split | 10; "RP guideline" | H | Y (heading "≤10 sets/muscle/session") | N (D12a) |
| weekly-split | autoregulation.py:1880, 1967-1968 | Tue-Fri split; observe 56 days, min 8 sessions | 56, 8; no origin recorded | E | N | n.a. |
| cut-hold-shadow | retention.py:66-103 | Shadow only: holds an add when baseline >= MV and perf >= 3 | perf 3 (`PERF_FLAT_OR_BETTER`); no origin recorded | H | N | n.a. |
| meaningful-dose | metrics.py:100; retention/execution | Dose day = at least 4 primary sets | 4; comment 2026-07-23 remediation | H | N | n.a. |
| region-touch | execution.py:42 | A region is touched at 2.0 credited anchor sets | 2.0; "a conservative default, not a physiological rule" | H | N | n.a. |
| volume-target-prior | selflab.py:1672-1698 | CONFIRMED prior multiplies a muscle target, clamped by its preregistered cap | cap_pct set at preregistration | E | N | n.a. |
| biceps-block | block_experiment.py:26-34, 273-279 | Left/right curl sets per session during the block | 4 base, 7 high, 2 sessions/wk, high >= 13, low 7-9, min change 2.0, ruled out below 1.0, 2.0 SD; protocol approved 2026-11-24 | E | Y (plan_lines text "overrides the biceps menu") | Y |

## Mesocycle, progression scoring, e1RM

| id | file:line | effect | thresholds (value; origin) | basis | prompt | agree |
|---|---|---|---|---|---|---|
| meso-length | mesocycle.py:32 | Planned block length | 7 weeks; raised from 5 on 2026-07-28 at Rob's request | E | N | n.a. |
| meso-rpe-ramp | mesocycle.py:280-282 | Week-by-week RPE band ramp and deload band | start (7.0, 8.0), end (8.5, 9.5), deload (6.0, 6.0); RIR periodization heuristic, no citation | H | Y (effort band in prompt) | N (D4) |
| e1rm-rep-cap | load_mechanics.py:246; mesocycle.py:546 | Epley reps capped | 12; "overestimates above ~10-12 reps", no citation | H | N | n.a. |
| rir-credit | load_mechanics.py:249, 267 | RIR credit added to reps | max 3; effective reps = LEAST(reps + clamp(10-rpe,0,3), 12); ENGINE_INVARIANTS #13 | H | Y (prompt L577) | N (D3) |
| e1rm-median-dev | mesocycle.py:568 | Outlier e1RM rejected beyond deviation from median | 0.35; no origin recorded | H | N | n.a. |
| rpe-slope | mesocycle.py:627, 631, 744 | RPE slope that demotes a stall | 0.10 RPE/wk (stated rationale only), 2 sets/wk | H | N | n.a. |
| perf-score-bands | mesocycle.py:641-649 | Israetel 1-5 score from OLS e1RM trend | +1.0, +0.5, -0.5, -1.0 %/wk; "Israetel 1-5" named, band values uncited | H | N | n.a. |
| perf-window | mesocycle.py:686, 772 | Trend window by history; min weeks | 12 / 9 / 6 weeks, n >= 3; no origin recorded | H | N | n.a. |
| tonnage-corroboration | mesocycle.py:703-711 | Tonnage corroborates a flat score | +/-0.5 %/wk; no origin recorded | H | N | n.a. |
| maintain-status | mesocycle.py:1141 | Maintain-tier status string "at MV" | n.a. | H | N | n.a. |
| layoff-reentry | prescriptor.py:85-88; metrics.py:1783-1784 | 14+ day gap sets reentry; lighter provisional loads | 14 days, haircut 0.05/month capped 0.20 ("judgement call, not fitted"), layoff 0.10 ("judgment"), reentry window 7 days; ENGINE_INVARIANTS #25: "judgment, not measured" | H | Y (L1172) | N (D6) |
| load-anchor-age | prescriptor.py:72, 77 | Fresh and extended anchor windows | 90, 365 days; no origin recorded | H | N | n.a. |
| rep-window-default | prescriptor.py:60 | Default rep window | (8, 12); "catalog centres on" | H | N | n.a. |
| grind-rpe | prescriptor.py:64 | RPE treated as a grind | 9.5; no origin recorded | H | N | n.a. |
| rep-out | prescriptor.py:561, 600 | Rep-out rule needs a day cap above the RPE | 9.0; `helms-2016-rir-rpe-resistance-training.md`, `intensity-of-effort-hypertrophy.md` | P | Y (prompt L584-591) | Y |
| pr-reanchor | prescriptor.py:93-98 | PR re-anchor timing | stale 4 weeks, lookback 26, max 5 asks; no origin recorded | H | Y (prompt L945 "RPE 9-10") | Y |
| per-hand-max | load_mechanics.py:303; workout_planner.py:2318 (#26) | A single-hand dumbbell above max is a contaminated row | 105 lb; Rob confirmed 2026-07-18 | G | N | n.a. |
| logging-switch | load_mechanics.py:55, 84 | Combined-to-per-hand logging switch dates | 2026-07-23, 2026-09-24; Rob's observed switch | G | N | n.a. |
| unilateral-weight | load_mechanics.py:109 | One single-arm set = half a set | 0.5; ENGINE_INVARIANTS #27 | G | N | n.a. |
| loadable-grid | loadable.py:55, 74, 77, 97 | Cluster tolerance, sparse grid, proof of gap, fallback step | 1.0 lb, 3, 10 sets, 5.0 lb; no origin recorded | H | N | n.a. |
| coarse-increment | autoregulation.py:1427 | Flags an implement with coarse steps | 7.0 % of top load; no origin recorded | H | Y (menu text) | Y |

## Exercise choice, rotation, order

| id | file:line | effect | thresholds (value; origin) | basis | prompt | agree |
|---|---|---|---|---|---|---|
| rotate-after | autoregulation.py:958 | Tenure-based rotation | 6 weeks; top of the 4-6 week window in `exercise-selection-hypertrophy.md` (vault confirms "rotate exercises every 4-6 weeks") | P | Y (menu `held Nwk`) | Y (stated as range, D9) |
| rotation-windows | autoregulation.py:963, 970-971, 977 | Stale trend, tenure window, live weeks, verified-within | 6 wk, 12 wk, 2 wk, 365 days; no origin recorded | H | N | n.a. |
| select-grounded | autoregulation.py:1015-1211 | Head deficit, length bias, SFR, progress, tenure swap, cross-muscle payoff, name; in-band rule relaxes lengthened to mid only, drops at most one SFR tier | "length bias is RCT-grade, a hard floor" (no citation id); Helms `helms-2018-lv4-exercise-selection.md`; Rauch/Balsalobre/Fonseca/Wakahara named in docstring | P | Y (menu tags) | Y |
| exercise-science-rows | migrations/0057-0060, 0064; autoregulation.py:1595 | Per-exercise rep_low, rep_high, length_bias, sfr_tier with citation columns | per-row values; citation ids stored per row, 0064 copies citations from vetted canonicals | P | Y (menu prints reps and citation) | n.a. |
| session-day | session_design.py:57-60 | Rotation Upper-A/Lower-A/Upper-B/Lower-B/Full; four-day only with enough sessions | 16 sessions in 28 days; `training-frequency-hypertrophy.md`, Helms templates | P | Y (via #26) | Y |
| anchor-order | session_design.py:24-29 | Anchor lift first | n.a.; `nunes-2020-exercise-order-strength-hypertrophy.md`, described as "a tracking rule, not a growth rule" | P | Y | Y |
| anchor-held | session_design.py:19-23, 67-70 | Anchor held per block, one rep range per block | n.a.; `variation-hypertrophy.md`, Israetel ch.5, `periodization-hypertrophy.md` | P | Y | Y |
| anchor-recent | session_design.py:247-249 | Anchor excluded if trained too recently | comment "48 h" (`training-frequency-hypertrophy.md`), code `.days <= 1` | P | N | N (D10) |
| session-check | session_design.py:293-376 | Day must match rotation unless override; open with an anchor; no compound after an isolation of the same primary; other-anchor exclusion | n.a. | H | Y (validator #26) | Y |
| order-tiers | session_order.py:65-74, 88-105, 139-165 | Benchmark, time-sensitive, compound, priority isolation, other, core; drop/trim order | no origin recorded | H | N | n.a. |
| session-minutes | session_order.py:18-29; workout_planner.py:1426, 2365 | 75-minute session; sets = min(16, mins*16//75); min trimmed sets 2 | 75, 16, 2; no origin recorded | E | Y | Y |
| compound-regex | session_design.py:78; prescriptor.py:570 | Compound detection | session_design includes pulldown; prescriptor does not | H | N | Y (resolved, D8) |
| hinge-defs | workout_planner.py:1495-1511; session_design.py:83; prescriptor.py:574 | Hinge detection | three differing lists | G | Y (L2468) | Y (resolved, D7) |
| hinge-block | workout_planner.py:2428-2469 (#19) | Hinge blocked on a pull-gated day, not overridable | n.a.; ENGINE_INVARIANTS #4 | G | Y | Y |
| equipment-avail | workout_planner.py:2295-2316 (#25) | Reject unavailable equipment | n.a.; `equipment_unavailable` (0103) | G | Y | Y |
| loggable-names | workout_planner.py:2263-2293 (#24) | Only Hevy-loggable names | n.a. | G | Y | Y |
| forbid-groups | workout_planner.py:2428-2469 | Forbidden groups and muscles rejected | n.a. | G | Y | Y |
| off-split | workout_planner.py:2811-2835 (#18) | Off-split muscle with at least 2 primary sets rejected | 2; no origin recorded | H | N | n.a. |
| rest-plan | workout_planner.py:2336-2347 | Rest plan carries no load and no RPE >= 6 | 6 | G | Y | Y |

## Planner validators and load ceilings

| id | file:line | effect | thresholds (value; origin) | basis | prompt | agree |
|---|---|---|---|---|---|---|
| set-cap-17 | workout_planner.py:2349-2369 (#17) | Over 16 sets or over 75 min rejected | 16, 75 (see session-set-target) | E | Y | Y |
| rpe-cap | workout_planner.py:1568 | Day RPE cap by intensity | rest 6, low 7, moderate 8, high 10; ENGINE_INVARIANTS #15 explains high 10 | H | Y | Y |
| effort-band | workout_planner.py:1444-1449 | Static RPE band by intensity | high (8,9), moderate (7,8), low (6,7), rest (6,6); no origin recorded | H | Y | N (D4) |
| deload-rpe | workout_planner.py:1569, 2504 | Deload RPE cap | 6.0 (L1569) vs reject only above 7 (L2504); comment L1438 "<=7" | G | Y (L1278 "<= 6") | N (D1) |
| z2-only | workout_planner.py:1570 | Z2-only day RPE cap | 5.0; no origin recorded | G | Y | Y |
| load-ceiling | workout_planner.py:1559, 1574, 1628, 2510-2570 | Ceiling = e1RM*1.03/(1+min(reps+rir,12)/30), using the HIGH end of the rep range | 1.03; no origin recorded | H | Y (as "ceiling {cap_pct}% @8 reps", L823, L1270) | N (D2) |
| load-cap-pct | workout_planner.py:1559 | Legacy percent cap, now gates only the UNVERIFIED warning | deload 70, rest 60, low 78, moderate 90, default 103; comment L523 "legacy display only"; no origin recorded | H | Y | N (D2) |
| coherence | workout_planner.py:2601 (rule 13) | Load must not imply RPE more than 1.5 below target; one-directional; uses LOW end of reps; skipped for rest, deload, reentry | 1.5; no origin recorded | H | Y (prompt "validator rejects ... more than 1.5 below") | Y |
| e1rm-robust | workout_planner.py:1636, 1639, 1666 | Outlier ratio, MAD rejection, 90-day e1RM window | 1.9; k 3.5, min_n 8, MAD 1.4826; 90 days; no origin recorded | H | N | n.a. |
| rep-window-check | workout_planner.py:2703-2752 | Prescribed reps outside exercise_science window rejected | below lo-2, above hi+3; no origin recorded | H | Y (menu prints window) | Y |
| volume-22 | workout_planner.py:2796-2804 (#22) | Direct sets above target + 1.0 rejected | 1.0; no origin recorded | H | Y | Y |
| emphasis-23 | workout_planner.py:2851-2903 (#23) | Lower bound for emphasis adds | 4 (`MEANINGFUL_DOSE_SETS`) | H | N | n.a. |
| design-26 | workout_planner.py:2906-2921 | Session-design check (number #26 reused with per-hand) | n.a. | H | Y | Y |
| clinical-21 | workout_planner.py:1481, 1789-1922, 2678-2701 | Clinical volume cap; relative cap 12; K < 3.0 or > 6.0, Hb < 10, troponin above ref_high, 90-day lab lookback | 12, 3.0, 6.0, 10, 90 days; no origin recorded | G | Y | N (D14) |
| warmup-caps | workout_planner.py:2072-2074 | Prescribed load ceiling and warmup count | 1500 lb, 4 sets; no origin recorded | G | N | n.a. |
| rpe-floor-log | workout_planner.py:2928-2944 | Loggable RPE floored | 6 | G | N | n.a. |
| target-rpe-required | workout_planner.py:2402-2411 | target_rpe required | n.a. | G | Y | Y |
| override-loosen | workout_planner.py:2379-2386 | Override loosens intensity one tier | 1 tier | H | N | n.a. |
| cut-cardio | workout_planner.py:175-179, 143, 260-266 | Cut-phase cardio and body-comp targets | 150 min/wk (also objective.py:28), lunch 30 min, steps 1500, drop 0.8, 0.5-1.0 %/wk; no origin recorded | H | Y | Y |
| cardio-bands | workout_planner.py:1042-1065 | VO2 to Z2 dose, grey-zone and hard-share flags | VO2 >= 50 / >= 42, grey > 15%, hard < 10%; no origin recorded | H | Y | Y |
| push-pull | workout_planner.py:991-994, 1236 | Push:pull ratio hints | 1.4 / 0.7 (L991) and 1.3 / 0.75 (L1236), "vault hints" | H | Y | N (D16) |

## Disagreements

Value conflicts verified in code. Each: both values with locations.

- D1. Deload RPE. `workout_planner.py:2504` rejects only `target_rpe > 7`; `_DELOAD_RPE_CAP = 6.0` (L1569), the per-exercise cap via `rpe_cap_for` (L1605), the validator message (L2507) and the prompt (L1278 "target RPE <= 6") use 6. A session target_rpe of 7 passes L2504. Comment L1438 also says "<=7".
- D2. Load ceiling. Prompt states "load ceiling {cap_pct}% of e1RM" (L1270) and "ceiling {cap_pct}% @8 reps" (L823), cap_pct from `load_cap_pct` (60/70/78/90/103, L1559). The validator enforces `rpe_derived_ceiling_kg` x 1.03 (L2559-2562); `load_cap_pct` gates only the UNVERIFIED warning (L2514, L2529); comment L523 says "legacy display only".
- D3. RPE to percent. Prompt L577 says "RPE 8 = 2 RIR = ~87% of your best single at those reps". The code's RIR-adjusted Epley (load_mechanics.py:267; docstring workout_planner.py:1618-1620) gives 0.75 at 8 reps and 0.714 at 10 reps for RPE 8 (computed from the formula; 0.857 only at 3 reps).
- D4. Effort band top. `EFFORT_RPE_BAND` high is (8, 9) (workout_planner.py:1444); the mesocycle ramp end is (8.5, 9.5) (mesocycle.py:281). On a ramp the high-day band top is 9.5; without it 9. The rep-out rule needs a top of at least 9.0 (prescriptor.py:600).
- D5. Detraining remedy. Prompt L979 "re-accumulate toward MEV (+2 sets/wk)"; `_decide` ramp step is 1 for non-emphasis (autoregulation.py:667) with `MAX_WEEKLY_ADD = 2` (L106); the climb to MEV is exempt from the step clamp.
- D6. Re-entry set count. Prompt L1172 "about 10-12 working sets a session"; the only enforced cap is 16 (workout_planner.py:2356). No validator ties 10-12 to `gates["reentry"]`.
- D7. Hinge definitions. RESOLVED 2026-12-15: one list in `training/movement_patterns.py`, the validator's wider set, so a rack pull, back extension, pull-through or kettlebell swing is a hinge everywhere (9 of 598 loggable lifts changed class: they no longer take a 1-RIR rep-out set and now flag a pull-gated anchor). The message no longer names hip thrust. Original finding: `_HINGE_PATTERNS` (workout_planner.py:1495) includes rack pull, pull-through, back/hyperextension, kettlebell swing; `session_design._HINGE_RE` (L83) and `prescriptor._HINGE_RE` (L574) list only deadlift, rdl, romanian, good morning, stiff-legged. The error message at workout_planner.py:2468 lists "hip thrust" as blocked while the comment (L1488-1494) and pattern list exclude it.
- D8. Compound regex. RESOLVED 2026-12-15: one definition in `training/movement_patterns.py`, the session design's (pulldown included, straight-arm and pallof excluded). Four band pulldown variants lose rep-out eligibility; cable and machine pulldowns keep it through the fixed-path rule. Original finding: `session_design._COMPOUND_RE` (L78-81) includes pulldown; `prescriptor._COMPOUND_RE` (L570) does not, though its comment says "same multi-joint pattern ... plus pulldowns".
- D10. Recency. `session_design.py:247-249` comment says "48 h between sessions"; code is `(today - logged[0]).days <= 1`.
- D14. Potassium. Code rejects below 3.0 or above 6.0 (workout_planner.py:1883); its message says "safe training range ~3.5-5.2".
- D16. Push:pull. Ratio hints 1.4 / 0.7 (workout_planner.py:991-994) vs 1.3 / 0.75 (L1236).

Documented-intentional or different-scope differences (not counted as disagreements):

- D9. Rotation window quoted as 4-6 weeks in the `_select_grounded` docstring and vault; code rotates at 6 (autoregulation.py:958) with a 12-week tenure window (L970).
- D11. `_rpe_drift_factor` min magnitude 0.8 (autoregulation.py:2228) vs `_rpe_headroom` 0.75 (L2250); code says intentional.
- D12a. `PER_SESSION_SET_CAP = 10` per muscle per session (autoregulation.py:1872) vs validator #22 cap of weekly target + 1.0 on direct sets (workout_planner.py:2798).
- D12b. Session total: 16 enforced (workout_planner.py:2356) vs "~20 sets" in menu text (autoregulation.py:3048, 1578).
- D13. e1RM reps: coherence uses real reps (workout_planner.py:2638 comment), ceiling uses reps capped at 12 (L1628); ceiling uses the HIGH end of the range, coherence the LOW end. Documented as intentional.
- D15. `exercise_muscle.credit` stores 0.5/0.3 while volume and validator #22 count 1.0; capacity `credit_ratio` still uses 0.5 (autoregulation.py:2490); comment workout_planner.py:2455-2459 acknowledges it.

## Counts

- Rules found: 99 table rows.
- Rows with at least one threshold carrying `no origin recorded`: 38 (some rows hold several such thresholds).
- Disagreements: 11 value conflicts (D1-D8, D10, D14, D16), plus 6 documented-intentional or different-scope differences (D9, D11, D12a, D12b, D13, D15).
