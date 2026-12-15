# Rule inventory: gates, load, readiness, deload, effort (plan section 2)

Read-only inventory, 2026-12-14, baseline = working tree on `main`. Facts come from reading the cited lines. "Origin" is only what the code or its comments say; nothing here was checked against the cited papers or vault notes. Basis classes: **G** gate/documented restriction, **P** reviewed population evidence (code cites a source; review status unknown), **E** personal experiment, **H** heuristic.

Scope read: `backend/src/shc/metrics.py`, `training_schedule.py`, `training/autoregulation.py`, `training/mesocycle.py`, `training/self_learning.py` (the task named `shc/self_learning.py`; the file is `training/self_learning.py`), plus the consumers that restate or enforce these values: `ai/workout_planner.py`, `ai/briefing.py`, `training/prescriptor.py`, `training/session_design.py`, `training/session_order.py`, `training/decision.py`, `training_availability.py`, and the skill prompt `~/.claude/skills/shc-workout/SKILL.md`.

Not inventoried here (volume/selection rules, belong to another inventory): `_decide` set-progression tree (`autoregulation.py:552-889`), protein gate (`:2172`), weekly capacity (`:2422`), perf-score-driven volume adds, exercise selection. `_decide`'s deload branch and leg-interference hold ARE included. `selflab` priors: the only gate/load hook found is `held_benchmark_lifts` (`autoregulation.py:1292`) and `TRIAL_HOLD_PER_WEEK`; no selflab prior was found that changes a gate threshold.

## 1. Rules

| id | defined at | what it does | basis | in LLM prompt? | prompt / code / validator agree? |
|---|---|---|---|---|---|
| readiness-weights | metrics.py:54-55, 1526-1549 | Weighted mean of HRV, sleep, RHR, subjective subscores; beta-blocker days reweight toward sleep/subjective | H | Score and tier printed only (workout_planner.py:652-656); weights not stated | n/a |
| hrv-subscore | metrics.py:756-759 | Maps HRV sigma to 0-100 | H | No | n/a |
| sleep-subscore | metrics.py:762-800 | Sleep score from duration, deep %, SpO2 bands | H | No | Code vs own comment disagree (D9) |
| rhr-subscore | metrics.py:803-813 | RHR 7d vs 28d baseline to 0-100 | H | No | n/a |
| subj-subscore | metrics.py:816-842 | Check-in 1-10 items to 0-100 | H | No | n/a |
| readiness-tier | metrics.py:845-852, 1558-1560 | score>=67 green, >=34 yellow, else red; subjective-only green demoted to yellow | H | Planner prints tier; planner uses `<34` at workout_planner.py:1361; skill defines tiers by recovery/HRV/sleep (SKILL.md:89-97) | No: skill tier rule differs from code (D2) |
| yellow-cap | metrics.py:1707-1724, 2103-2113 | Yellow caps HIGH to MODERATE only when it is a real deviation; red caps to LOW | H | Skill matrix gives YELLOW a fixed moderate plan (SKILL.md:99-105) | No (D3) |
| hrv-red-cap | metrics.py:1891-1893 | HRV sigma < -1.5 caps intensity LOW | H | briefing.py:57-58; SKILL.md:93-95 | No (D1) |
| baseline-min-nights | metrics.py:60, 940, 957 | HRV and skin-temp baselines used only with >=14 valid nights | H | No | n/a |
| skin-temp | metrics.py:1894-1912 | >=0.9 F note only; >=2.0 F caps LOW and sets z2_only | H (personal replay, not an experiment) | SKILL.md:114 (>= +0.5 C forces Active Recovery); validator enforces z2_only (workout_planner.py:2480-2487) | No (D4) |
| spo2-cap | metrics.py:1913-1916 | SpO2 < 92 caps LOW | G (clinical threshold per comment) | briefing.py:53-54 ("SpO2 < 95% is a flag") | Message vs behavior differ (D5) |
| spo2-burden | metrics.py:1687-1688, 1921-1931 | >=8 of 14 nights <95 with >=10 scored nights: note, never caps | H | briefing.py:263 flags <95 | Consistent (note only) |
| rr-sentinel | metrics.py:1942-1957 | RR delta >=1.0 bpm AND corroborated: cap MODERATE; >=0.5: watch note | P (Bourdillon cited) | briefing.py:259 states >=1.0 only | Prompt omits corroboration requirement (D12) |
| illness-corroboration | metrics.py:1682-1686, 1727-1748 | Decides whether RR rise counts as illness | H | No | n/a |
| illness-flag | metrics.py:2024-2026 | Check-in illness flag forces rest | G (self-report) | planner prints ILLNESS (workout_planner.py:714) | Consistent |
| whoop-stale | metrics.py:1765-1775, 1884-1889 | WHOOP recovery >2 days old: cap MODERATE, safety caps blind | H | briefing.py:61 says data gaps >3 days | No (D6) |
| sleep-stale | metrics.py:1778-1780, 1969 | Sleep rows >2 days old disable sleep-derived flags | H | No | n/a |
| sleep-fragmentation | metrics.py:1959-2003 | >=2 of 4 sleep markers cap MODERATE; one marker is a note | P (Vitale 2019 for cycles only) | No | n/a |
| sleep-band-fit | training/self_learning.py:788-800, 830-868; metrics.py:1853-1872 | Personal P80 disturbance / P20 cycle bands, loosen-only | H | No | n/a |
| stress-note | metrics.py:71-78, 2012-2022 | >=50% of last 7 days over 15% high-stress: note, never caps | P (WHOOP's published 15%) | No | n/a |
| recovery-missing | metrics.py:2629-2634 | No recovery data at all: cap MODERATE | H | No | n/a |
| travel-cap | metrics.py:2247-2249 | Travel flag caps MODERATE | H | No | n/a |
| propranolol-shift | metrics.py:40-44, 2252-2258 | Dosed day: HR zones -20 bpm, kcal x1.25 | G (medication flag), magnitude H | planner prints values (workout_planner.py:502-509); briefing.py:49-51 names flag only | Consistent |
| acwr-windows | metrics.py:1160-1172, 113; self_learning.py:297-410 | Uncoupled ACWR: acute 7d / chronic 21d, ratio None if <7 nonzero chronic days | P (Lolli 2019, Windt & Gabbett 2019 cited) | planner.py:680 says "uncoupled 7:21" | Fitter mirrors gate (ENGINE_INVARIANTS 1); prompt zone labels differ (D7) |
| res-acwr-gates | metrics.py:87, 1829-1841, 2044-2065 | Resistance ACWR >1.5 cap MODERATE, >1.8 cap LOW, >2.0 cap LOW (never rest) | H (comment says heuristic) | Planner labels >1.3 "HIGH", 0.8-1.3 "safe" (workout_planner.py:673-690); briefing.py:59-61; SKILL.md:252 | No (D7, D8) |
| res-acwr-no-fit | metrics.py:1829-1841; self_learning.py:523-531 | Resistance bands never personalized | H | No | Consistent with ENGINE_INVARIANTS 6 |
| cond-acwr-forbid | metrics.py:88, 1593-1651, 2088-2096 | Conditioning ACWR >1.8 forbids legs | H (comment cites "field-sport evidence", no source) | planner.py:692 "gates court/legs" | Consistent in direction |
| cond-acwr-hold | metrics.py:93, 1631-1651; autoregulation.py:673-677, 706-709 | Conditioning ACWR >1.5 holds lower-body set volume | H | SKILL.md:34, 115 (hold, no number) | Consistent |
| cond-acwr-note | metrics.py:2097-2098 | Conditioning ACWR >1.3: note only | H | planner.py:692 marks >1.3 "HIGH" | Consistent as a flag |
| cond-acwr-personal | metrics.py:120, 1623-1625; training/self_learning.py:289-294, 435-437, 465-513, 563-654 | Personal conditioning forbid band: P80 of weekly ratios, tighten needs 24 weeks AND outcome support, step and floor clamps | H | rob_model.py:244-254 exposes it | n/a |
| cond-blind | metrics.py:2070-2087; autoregulation.py:405-441 | Stale WHOOP nulls conditioning ACWR; propranolol day bypasses it | H | No | n/a |
| same-day-pickleball | metrics.py:2165-2167 | Pickleball today forbids legs until tomorrow | H | planner.py:1096-1098 (leg debit, no rule) | n/a |
| muscle-rest | metrics.py:100, 1236-1254, 2125-2148 | Per-muscle rest after a "meaningful dose": legs 2d (3d if last RPE>=9), push/pull 2d (1d if last RPE<=6.5) | H | briefing.py:62 "48h minimum, 72h preferred for compound lower body" | No (D10) |
| group-forbid-derivation | metrics.py:2156-2160 | Group forbidden only when every muscle in it is locked | H | No | n/a |
| soreness-gate | metrics.py:2172-2207 | Sev 3 + objective under-recovery forbids group; else caps MODERATE; >=2 sev-2 muscles cap MODERATE | P (Damas 2016 cited) | planner prints soreness labels (workout_planner.py:722) | n/a |
| soreness-volume-block | autoregulation.py:101, 323-356, 698-702 | Mean soreness >=2.0 over 7d: back off one set | H | No | n/a |
| layoff-reentry | metrics.py:1783-1811, 2637-2641; prescriptor.py:85-89, 438 | >=14-day gap flags re-entry; week-1 effort band; lighter loads | H | planner.py:1170-1174 ("10-12 working sets"); coherence check skipped (workout_planner.py:2607) | Set count capped at 12 by `validate_reentry_set_cap` (D13, resolved) |
| e1rm-regression-deload | metrics.py:2215-2244, 2350-2455 | Peak e1RM drop >3% (recent half vs prior half of 56d) sets deload_required | H (comment says vault does not support it) | planner.py:984 labels it "(4wk)"; planner.py:1366-1367 uses -5 | No (D11, D14) |
| regression-cause | metrics.py:2327, 2339, 2458-2521 | Drop with <2 sets/wk or >=14-day gap is "detrain": no deload | P (vault notes named in comments) | planner.py:976-983 | Consistent |
| deload-cooldown | metrics.py:1570, 2524-2539, 2569 | No new regression/signal deload within 9 days of a prescribed one | H | No | n/a |
| deload-muscle-count | autoregulation.py:226, 264-290; self_learning.py:1638-1645, 1687-1828 | Deload when >=3 muscles regress (perf<=2) or >=3 at MRV; personal threshold clamp [2,4] | H (comment: "RP population value") | No | Literal 3 duplicated (D15) |
| detrained-exclusion | autoregulation.py:293-320 | Muscles under MV or with 2 zero weeks do not count as fatigued | P (vault MV note) | No | n/a |
| effort-overreach | autoregulation.py:2285-2287, 2293-2357, 274-278 | Weekly RPE >=0.5 above baseline (plus planned ramp) AND >=8.0, with >=1 regressing muscle, triggers deload | H | No | n/a |
| perf-score | mesocycle.py:562-660, 662-748 | Trend bands that define "regressing" (perf<=2) and "progressing" | H ("Israetel 1-5") | No | n/a |
| calendar-deload | mesocycle.py:32-47, 1187-1213; autoregulation.py:2579-2600; metrics.py:2642-2647 | 7 accumulation weeks then deload; calendar deload suppressed after layoff | H (Rob's request) | SKILL.md:48 example "Week 1 of 5" | Example text only (D16) |
| deload-session | autoregulation.py:631-656; workout_planner.py:1557-1558, 1569, 2488-2508 | Deload week: volume halved, effort cap 6.0, validator rejects deload plan above moderate or RPE 7 | H (comment: "RP: deloads typically 30-50% of MEV") | workout_planner.py:1278, 2507 | No (D17) |
| meso-rpe-band | mesocycle.py:273-322 | Target RPE band ramps (7-8) to (8.5-9.5) across the block, deload (6,6) | H | workout_planner.py:1458, 1466-1475; prompt "RPE 8 = 2 RIR" (:577) | Consistent |
| rpe-cap-by-intensity | workout_planner.py:1562-1607, 2470-2480 | Max target RPE per gate tier; validator rejects higher | H | workout_planner.py:524, 569-578 | Consistent; see D18 |
| rpe-effort-band | workout_planner.py:1440-1475 | Static RPE band per tier when no mesocycle | H | Prompt (:569-578) | Consistent |
| load-cap-pct | workout_planner.py:1536-1559, 2514-2535 | Legacy % of e1RM ceiling per tier; now display plus unverified-lift warning | H | planner.py:1270 prints it | Consistent |
| rpe-coherence | workout_planner.py:2183-2192, 2595-2650 | Prescribed weight must imply RPE within 1.5 of target | H | planner.py:553 ("more than 1.5 below") | Docstring disagrees with code (D19) |
| rpe-floor | workout_planner.py:2925-2945; volume.py:82 | RPE below 6 does not count and loaded targets are floored to 6 | H | planner.py:546-548; SKILL.md:103 (RED matrix RPE 5) | No (D20) |
| session-target-rpe-required | workout_planner.py:2398-2410 | Non-rest, non-deload plan must carry target_rpe | G (internal contract) | Prompt mentions EFFORT_RPE_BAND | Consistent |
| rpe-drift-damper | autoregulation.py:2225-2247; ai/quality.py:32-60 | 14d signed RPE drift >=0.8 shrinks volume adds to a 0.5 floor | H | No | n/a |
| rpe-headroom | autoregulation.py:2250-2275, 2360-2419; mesocycle.py:627-631 | Sustained under-target RPE converts "add set" into "add load" | H | planner.py:595 mentions RPE logging only | n/a |
| rpe-echo | autoregulation.py:2278-2283 | Flags logged RPE equal to prescription; visibility only | H | No | n/a |
| rep-out | prescriptor.py:556-606 | Last set of fixed-path/single-joint lifts becomes a 1-RIR rep-out when block band reaches RPE 9 | P (intensity-of-effort-hypertrophy.md named) | planner.py:581-590 | Consistent |
| grind-rpe | prescriptor.py:62-64 | Logged RPE >=9.5 repeats the last exposure | H | No | n/a |
| z2-only-rpe | workout_planner.py:1570, 2482 | z2_only gate allows RPE <=5 and no load | H | planner.py:2485 message | Consistent |
| session-rotation | session_design.py:50-60, 212-290 | Rotation Upper/Lower/Full, 4-day split if >=16 sessions in 28d, 48h same-region rule | P (training-frequency-hypertrophy.md for 48h, comment :247-248) | planner prints session block | See D21 |
| weekly-split | autoregulation.py:1872-1960, 1967-2005 | Tue-Fri 4-session skeleton; real weekdays from 56d history with >=8 sessions | H | planner.py:3144 prints cap | See D21 |
| schedule-slots | training_schedule.py:42-47, 75-107, 136-139, 162-172 | Which days are usable, foundational session count, 48h rule, court adjacency preference | H (shadow mode, not live) | No | See D21, D22 |
| availability-window | training/decision.py:23, 105; decision_build.py:29-34; training_availability.py:17-20 | Gym minutes default/zero handling, short-window variant | H | decision text only | See D22 |
| session-window | workout_planner.py:1426, 2365-2370; session_order.py:15-29 | 75 minute window caps sets and duration | H | planner.py:3220 (60 for midday) | Consistent |
| two-a-day | workout_planner.py:3062, 3087, 3106-3109, 3216-3222 | Second lift only if ACWR<=1.3, recovery GREEN, no deload, >=4h; ACWR>1.5 no extra load | H | Prompt-only | Enforced by `_validate_midday` (dashboard.py, `midday_*` codes): lifting on the resistance arm (> 1.5), cardio on the conditioning arm (> forbid, 1.8 by default), live uncoupled scale (D23, resolved) |
| conditioning-guidance | workout_planner.py:1036-1068, 175 | Z2 dose by VO2max (50/42), grey zone <15%, hard pole >=10%, 150 min cut-phase cardio | H (polarized model named) | Prompt-only | n/a |
| pickleball-150 | SKILL.md:116, 181; ai/vault.py:1016-1019 | 150 min/wk pickleball: Z2-only finisher, cite concurrent-training notes | H (plan sec. 2 calls it a heuristic) | Prompt-only | Advisory by decision: a vault-retrieval signal and skill prose, not a gate (D24, resolved) |
| competitive-load-mult | metrics.py:602-606 | Defined x1.25 for DUPR match days | H | No | No caller found by grep (D25) |

## 2. Thresholds and origins

| rule id | threshold | value | file:line | stated origin |
|---|---|---|---|---|
| readiness-weights | default weights hrv/sleep/rhr/subj | 0.40/0.30/0.20/0.10 | metrics.py:54 | "heuristic priors" (comment :53), panel review M8 |
| readiness-weights | beta-blocker weights | 0.15/0.50/0.10/0.25 | metrics.py:55 | same comment, personal_context "use RPE not HR" |
| hrv-subscore | slope and midpoint | 50 + 25*sigma, clamp 0-100 | metrics.py:759 | no origin recorded |
| sleep-subscore | duration cutoffs and scores | 7.5/6.5/5.5/4 h to 100/75/50/25/10 | metrics.py:768-777 | no origin recorded |
| sleep-subscore | deep % cutoffs | 0.18/0.13/0.08 | metrics.py:781-788 | "13-23% is healthy" (:778), no citation |
| sleep-subscore | SpO2 cutoffs | 96/94/92 | metrics.py:792-799 | "< 95 average is a flag for untreated OSA" (:789), no citation |
| sleep-subscore | component weights | 0.5/0.3/0.2 | metrics.py:800 | no origin recorded |
| rhr-subscore | slope | 50 - pct*250 | metrics.py:813 | panel review M12 (smoothing rationale), no number origin |
| subj-subscore | item scale | x10, inverted for stress/soreness | metrics.py:831-839 | no origin recorded |
| readiness-tier | green / yellow floors | 67 / 34 | metrics.py:848-850 | no origin recorded for 67/34; :1685 calls 67 "WHOOP green floor" |
| readiness-tier | subjective-only demotion | green becomes yellow | metrics.py:1558-1560 | reasoning in comment, no citation |
| yellow-cap | score floor | 50.0 | metrics.py:1707 | derived in comment (poor-sleep baseline day); overload-principle-hypertrophy.md and manresa-rocamora-2021 named as context, not for the number |
| yellow-cap | HRV sigma | -1.0 | metrics.py:1708 | "graded step under the existing -1.5 sigma" (:1705-1706) |
| hrv-red-cap | HRV sigma | -1.5 | metrics.py:1891 | no origin recorded |
| baseline-min-nights | nights | 14 | metrics.py:60 | panel review M7/M13, no number origin |
| skin-temp | note floor | 0.9 F | metrics.py:1894 | replay vs 9 self-reported sick episodes (:1895-1900) |
| skin-temp | cap (fever) | 2.0 F | metrics.py:1686, 1901 | "too large to be peripheral vasodilation alone" (:1686), no citation |
| spo2-cap | SpO2 | 92.0 | metrics.py:1913 | "clinical threshold" (:1914), no citation |
| spo2-burden | min scored nights / flag nights / line | 10 / 8 / 95 | metrics.py:1687-1688, 1921-1926 | no origin recorded |
| rr-sentinel | cap / note | 1.0 / 0.5 bpm | metrics.py:1946, 1953 | Bourdillon et al. (:1936); RR beat chance 6/9 vs 2.5/9 (:1899) |
| illness-corroboration | HRV sigma | -1.0 | metrics.py:1682 | allergic-rhinitis note and "4-10% PPV" cited in comment (:1678-1679) |
| illness-corroboration | recovery | 50.0 | metrics.py:1683 | no origin recorded |
| illness-corroboration | RHR elevation | 8.0 % | metrics.py:1684 | no origin recorded |
| illness-corroboration | green recovery | 67.0 | metrics.py:1685 | "WHOOP green floor" |
| whoop-stale | days | >2 | metrics.py:1775 | "same 48h window" (:1877), no origin recorded |
| sleep-stale | days | >2 | metrics.py:1780 | no origin recorded |
| sleep-fragmentation | cycles | <4.0 (population) | metrics.py:127 | Vitale 2019 (:1960-1961) |
| sleep-fragmentation | disturbances | >=12.0 (population) | metrics.py:126 | no origin recorded |
| sleep-fragmentation | efficiency | <75 % | metrics.py:1977 | no origin recorded |
| sleep-fragmentation | performance | <60 % | metrics.py:1991 | no origin recorded |
| sleep-fragmentation | markers needed | >=2 | metrics.py:1994 | corroboration rule "same as soreness M11" (:1964-1965) |
| sleep-band-fit | min nights / lookback / percentiles | 30 / 180 d / P80, P20 | self_learning.py:788, 794, 800 | rationale in comments, no citation |
| stress-note | day threshold | 0.15 | metrics.py:71 | WHOOP behavior-impact model (:68-70) |
| stress-note | rate / min days | 0.5 / 4 | metrics.py:76, 78 | rationale in comment (~11 pp spread), no citation |
| recovery-missing | cap | MODERATE | metrics.py:2629 | no origin recorded |
| travel-cap | cap | MODERATE | metrics.py:2247 | no origin recorded |
| propranolol-shift | HR shift / kcal mult | 20 bpm / 1.25 | metrics.py:43-44 | "HR suppressed ~15-25 bpm, kcal under-counted ~20-30%" (:40), no citation |
| acwr-windows | acute / chronic | 7 d / 21 d, uncoupled | metrics.py:1160-1169 | Lolli 2019; Windt & Gabbett 2019 (comment); panel review M2 |
| acwr-windows | min nonzero chronic days | 7 | metrics.py:113 | rationale in comment, no number origin |
| res-acwr-gates | MOD / LOW / REST | 1.5 / 1.8 / 2.0 | metrics.py:87 | "Gabbett"; "HEURISTIC priors" (:83-86) |
| cond-acwr-forbid | forbid legs | 1.8 | metrics.py:88 | "stronger (field-sport) evidence" (:86), no source; rob_model.py:49 names acute-chronic-workload-ratio.md |
| cond-acwr-hold | hold legs | 1.5 | metrics.py:93 | no origin recorded |
| cond-acwr-hold | gap hold to forbid | 0.3 | metrics.py:1631 | "population gap is fixed at 0.3" (:91), no origin recorded |
| cond-acwr-hold | nudge inside forbid | 0.05 | metrics.py:1650 | no origin recorded |
| cond-acwr-note | note line | 1.3 | metrics.py:2097 | no origin recorded |
| cond-acwr-personal | percentile / min weeks | P80 / 12 | self_learning.py:294, 289 | no origin recorded |
| cond-acwr-personal | tighten min weeks | 24 | metrics.py:120 | rationale in comment, no citation |
| cond-acwr-personal | outcome support | >=5 weeks, recovery delta <= -3.0, perf delta <= -0.15 | self_learning.py:435-437 | DECISIONS.md 2026-07-23 (:434), numbers not sourced |
| cond-acwr-personal | tighten step / floor factor | 0.1 / 0.85 | self_learning.py:563-564 | rationale in comment, no citation |
| same-day-pickleball | days since pickleball | ==0 | metrics.py:2165 | rationale in comment, no citation |
| muscle-rest | dose sets | 4 | metrics.py:100 | remediation 2026-07-23 (DECISIONS.md), no number origin |
| muscle-rest | dose filter | reps 5-30, RPE >=6.0, 28 d | metrics.py:1250-1254 | "mirror weekly_muscle_volume" (:1235) |
| muscle-rest | legs rest | 2 d, 3 d if RPE>=9.0 | metrics.py:2136 | "vault: raise frequency" (:2131), no note named |
| muscle-rest | push/pull rest | 2 d, 1 d if RPE<=6.5 | metrics.py:2138-2140 | "calibrated to a near-failure session" (:2117), no citation |
| soreness-gate | severities | 3 acute, 2 moderate, >=2 muscles | metrics.py:2181-2203 | Damas 2016 (:2183), panel review M11 |
| soreness-gate | objective under-recovery | tier yellow/red or HRV < -1.0 | metrics.py:2188-2190 | no origin recorded |
| soreness-volume-block | mean severity / window | 2.0 / 7 d | autoregulation.py:101, 324 | no origin recorded |
| layoff-reentry | gap / reentry window | 14 d / 7 d | metrics.py:1783-1784 | no origin recorded |
| layoff-reentry | haircut layoff / per month / max / fresh anchor | 0.10 / 0.05 / 0.20 / 90 d | prescriptor.py:85-87, 72 | "judgment, not a measured value" (:87); "judgement call" (:82) |
| e1rm-regression-deload | trigger | -3.0 % | metrics.py:2215 | comment says the vault does not support the -3% trigger (:2314-2316) |
| e1rm-regression-deload | window / min sets / RPE floor / min days / min per half | 56 d / 6 / 7 / 4 / 2 | metrics.py:2383, 2396, 2426, 2436, 2449 | no origin recorded |
| e1rm-regression-deload | RPE coverage skew | 0.25 | metrics.py:2304 | derived in comment (~2.5% worst case) |
| regression-cause | MV | 2.0 sets/wk | metrics.py:2327 | volume-landmarks-mev-mav-mrv.md (:2323-2326) |
| regression-cause | zero-exposure gap | 14 d | metrics.py:2339 | periodization-strength-phases.md, bompa-2021-ch6-annual-plan.md (comment notes the vault conflicts: 2 vs 4 weeks) |
| deload-cooldown | days | 9 | metrics.py:1570 | no origin recorded |
| deload-muscle-count | muscles | 3 | autoregulation.py:226 | "RP population value" (:240), no citation |
| deload-muscle-count | regressing perf | <=2 | autoregulation.py:265 | no origin recorded |
| deload-muscle-count | personal clamp / min events | [2,4] / 4 | self_learning.py:1641-1642, 1638 | rationale in comment |
| effort-overreach | rise / floor / baseline weeks / min weeks | 0.5 / 8.0 / 8 / 3 | autoregulation.py:2285, 2287, 2295, 2340 | rationale in docstrings, no citation |
| perf-score | slope bands | 1.0 / 0.5 / -0.5 / -1.0 %/wk | mesocycle.py:641-648 | "Israetel 1-5", no number origin |
| perf-score | windows | 12 / 9 / 6 weeks, min 3 | mesocycle.py:686, 684 | no origin recorded |
| perf-score | contamination cut | 35 % of median | mesocycle.py:568 | rationale in comment |
| perf-score | RPE slope / min sets | 0.10 RPE/wk / 2 | mesocycle.py:627, 631 | rationale in comment, no citation |
| calendar-deload | planned weeks | 7 | mesocycle.py:32 | Rob's request 2026-07-28 (docstring) |
| deload-session | volume factor / floor | x0.5 / 0.4 x MEV | autoregulation.py:645-646 | "RP: deloads typically 30-50% of MEV" (:645), no citation |
| deload-session | effort cap / load cap | RPE 6.0 / 70 % | workout_planner.py:1569, 1558 | no origin recorded |
| deload-session | validator RPE ceiling | 7 | workout_planner.py:2504 | no origin recorded |
| meso-rpe-band | start / end / deload | (7,8) / (8.5,9.5) / (6,6) | mesocycle.py:280-282 | RIR periodization comment; overload-principle-hypertrophy.md cited at metrics.py:1699 |
| rpe-cap-by-intensity | rest/low/moderate/high | 6/7/8/10 | workout_planner.py:1568 | invariant 5 reasoning (:1563-1567), no citation |
| rpe-cap-by-intensity | high-day headroom | 1.03 | workout_planner.py:1574 | invariant 5 reasoning |
| rpe-effort-band | high/moderate/low/rest | (8,9)/(7,8)/(6,7)/(6,6) | workout_planner.py:1445-1449 | "vault's 0-2 RIR hypertrophy standard" (:1434), no note named |
| load-cap-pct | rest/low/moderate/high/deload | 60/78/90/103/70 | workout_planner.py:1558-1559 | no origin recorded |
| rpe-coherence | tolerance | 1.5 RPE | workout_planner.py:2601 | reasoning in comment |
| rpe-floor | RPE | 6 | workout_planner.py:2937; volume.py:82 | Hevy picker floor (:2931) |
| rpe-drift-damper | min sessions / magnitude / floor | 5 / 0.8 / 0.5 | autoregulation.py:2227-2228, 2247 | no origin recorded |
| rpe-drift-damper | window | 14 d | ai/quality.py:32 | no origin recorded |
| rpe-headroom | magnitude | -0.75 | autoregulation.py:2250 | rationale in docstring |
| rpe-echo | min sets / share | 20 / 0.8 | autoregulation.py:2282-2283 | no origin recorded |
| rep-out | RPE / eligibility | 9.0 / non-hinge, fixed-path or single-joint | prescriptor.py:561 | intensity-of-effort-hypertrophy.md (:556) |
| grind-rpe | RPE | 9.5 | prescriptor.py:64 | no origin recorded |
| z2-only-rpe | RPE | 5.0 | workout_planner.py:1570 | no origin recorded |
| session-rotation | 4-day split trigger | >=16 sessions / 28 d | session_design.py:60 | comment only ("2x/week needs 4 sessions") |
| session-rotation | same-region gap | 48 h | session_design.py:247-248 | training-frequency-hypertrophy.md |
| weekly-split | observe days / min sessions | 56 / 8 | autoregulation.py:1967-1968 | measured 2026-10-03 (docstring) |
| schedule-slots | min useful / short / foundational | 20 / 45 / 3 min, sessions | training_schedule.py:43, 45, 47 | no origin recorded |
| schedule-slots | trial hold | 2 per week | training_schedule.py:175 | "(selflab)" comment, no prior id |
| availability-window | short variant / short flag / stale fact | 30 / <45 / 28 d | decision.py:23, 105, 24 | no origin recorded |
| availability-window | gym / court max | 300 / 480 min | training_availability.py:19-20 | no origin recorded |
| session-window | minutes | 75 | workout_planner.py:1426 | no origin recorded |
| two-a-day | ACWR / gap / sets | <=1.3 / 4 h / 8-10 | workout_planner.py:3062, 3056 | no origin recorded |
| two-a-day | ACWR hard stop / light | >1.5 / >1.3 | workout_planner.py:3106-3108 | no origin recorded |
| conditioning-guidance | VO2 bands / Z2 dose | 50, 42 | workout_planner.py:1041-1046 | no origin recorded |
| conditioning-guidance | grey / hard share | 0.15 / 0.10 | workout_planner.py:1059, 1065 | "polarized model" (:1062) |
| conditioning-guidance | cut cardio | 150 min/wk | workout_planner.py:175 | no origin recorded |
| pickleball-150 | minutes | 150 | SKILL.md:116 | no origin recorded; vault.py:1016-1019 also uses 60 and 150 for retrieval |
| competitive-load-mult | multiplier | 1.25 | metrics.py:606 | "heuristic prior ... not a validated coefficient" (:604-605) |

## 3. Disagreements

- **D1 HRV tiers.** Prompts: briefing.py:57-58 and SKILL.md:93-95 give green >= -0.5 sigma, yellow -1.5 to -0.5, red < -1.5. Code: the only HRV gate is `< -1.5` to LOW (metrics.py:1891). There is no -0.5 boundary in code; HRV enters readiness continuously (metrics.py:759) and a yellow cap triggers at <= -1.0 (metrics.py:1708).
- **D2 Readiness tier definition.** SKILL.md:89-97 defines tier from recovery score, HRV and sleep hours (and adds "sleep < 5h" and skin temp as RED vetoes). Code tier is a composite score >=67 / >=34 (metrics.py:848-850); sleep hours and skin temp do not veto the tier. workout_planner.py:1361 uses `< 34`.
- **D3 Yellow handling.** SKILL.md:99-105 gives yellow a fixed moderate matrix. Code caps on yellow only when it is a "real deviation" (metrics.py:1711-1724, 2103-2110); a baseline-yellow day is not capped.
- **D4 Skin temp.** SKILL.md:95, 114: >= +0.5 C (about 0.9 F) means RED / Active Recovery only. Code: 0.9 F is note-only; cap and z2_only start at 2.0 F (about 1.1 C) (metrics.py:1894-1912).
- **D5 SpO2 cap.** Reason text says "cap intensity LOW" (metrics.py:1916) but the assignment only lowers from `high` (metrics.py:1915); a `moderate` day stays moderate.
- **D6 Stale-data window.** briefing.py:61 "Data gaps > 3 days"; code stale is > 2 days (metrics.py:1775, 1780).
- **D7 ACWR zones in prompts.** workout_planner.py:673-690 and briefing.py:522-523 label 0.8-1.3 "safe/usual" and > 1.3 "HIGH". Resistance gates first act at > 1.5 (metrics.py:87); conditioning forbid > 1.8, hold > 1.5, note > 1.3. The prompts also quote the pooled `acwr`, while gates use the split arms.
- **D8 Purpose of ACWR gates.** metrics.py:83-86: resistance arm is "not a validated injury-risk gate". metrics.py:1829-1831: the same bands are "absolute injury-spike ceilings (Gabbett)". briefing.py:60: ACWR is "not an injury predictor". The constant named `RES_ACWR_REST` (2.0) applies the same cap (LOW) as the 1.8 band (metrics.py:2044-2057), not rest.
- **D9 Sleep subscore weights.** Comment at metrics.py:767 says duration is "60% weight"; code weights it 0.5 (metrics.py:800).
- **D10 Muscle rest.** briefing.py:62: "48h minimum, 72h preferred for compound lower body". Code: legs 48h by default, 72h only if last session RPE >= 9 (metrics.py:2136); push/pull 48h, 24h if RPE <= 6.5 (metrics.py:2138-2140).
- **D11 Regression window label.** Gate field and prompt say 4 weeks (`e1rm_regression_4wk_pct`, metrics.py:2216; workout_planner.py:984). Detector window is 56 days (metrics.py:2383).
- **D12 RR sentinel.** briefing.py:259 flags RR delta >= 1.0 as an illness sentinel without the corroboration requirement code applies (metrics.py:1946).
- **D13 Re-entry set count.** RESOLVED 2026-12-15: the validator now refuses a re-entry-week plan over 12 working sets (`validate_reentry_set_cap`, registered), and the prompt says 12 or fewer with 10-12 typical. Original finding: workout_planner.py:1172-1174 asks for "10-12 working sets"; no code or validator references that number (grep of `reentry` found only the effort band, haircut and coherence skip).
- **D14 Regression thresholds.** Gate triggers deload at < -3.0 % (metrics.py:2215); planner suggests a deload question at < -5 % (workout_planner.py:1366-1367).
- **D15 Deload muscle threshold.** Literal 3 appears as `"population_threshold": 3` (self_learning.py:1717, 1820) alongside the constant `DELOAD_MUSCLE_THRESHOLD = 3` (autoregulation.py:226); they agree today but are not linked.
- **D16 Block length.** `DEFAULT_PLANNED_WEEKS = 7` (mesocycle.py:32); SKILL.md:48 example shows "Week 1 of 5". Example text only.
- **D17 Deload effort ceiling.** Cap constant `_DELOAD_RPE_CAP = 6.0` (workout_planner.py:1569) and the error message says "RPE <= 6" (:2507), but the check rejects only `target_rpe > 7` (:2504). Per-exercise check uses 6.0 via `rpe_cap_for` (:2471-2480).
- **D18 RPE cap default.** `rpe_cap_for` falls back to 9.0 for an unknown intensity (workout_planner.py:1607) while the `high` entry is 10.0 (:1568).
- **D19 Coherence check.** Docstring: "+/-7.5% tolerance", "HIGH days only" (workout_planner.py:2183-2188). Code: 1.5 RPE tolerance (:2601) applied to every non-rest, non-deload, non-reentry day (:2603-2607).
- **D20 RPE floor.** SKILL.md:103 RED matrix prescribes RPE 5 on a loaded primary compound; the engine floors loaded targets to 6 (workout_planner.py:2937-2945) and counts sets below 6 as zero volume (volume.py:82).
- **D21 Sessions per week.** `WEEKLY_SPLIT` has 4 sessions (autoregulation.py:1880-1885); session_design uses a 3-day cycle unless >= 16 sessions in 28 days (session_design.py:58-60, 225-226); training_schedule plans 3 foundational sessions (`FOUNDATIONAL = 3`, training_schedule.py:47) with a 3-item `_ROTATION` (:50).
- **D22 Short-session cutoffs.** Three different minute values: `MIN_USEFUL_MIN = 20` and `SHORT_SESSION_MIN = 45` (training_schedule.py:43, 45), `SHORT_WINDOW_MIN = 30` (decision.py:23), and a literal 45 in `_reasons` (decision.py:105). 45 is duplicated, not shared.
- **D23 Two-a-day gates.** RESOLVED 2026-12-15 on Rob's call (arms, live scale): midday lifting is refused when the resistance ACWR is above 1.5 or unknown, midday cardio and court work when the conditioning ACWR is above the personalized forbid cutoff (1.8 by default); the pooled ratio and the 1.3 and 1.5 coupled cutoffs are gone, the prompt says the same, and the day's own gate still caps intensity. CORRECTED earlier the same day: the inventory missed the midday route. `_validate_midday` (dashboard.py) enforces every prompt condition: ACWR > 1.5 passive only, > 1.3 no lifting, four hours between lifts, green readiness with ACWR <= 1.3, different muscle groups from the morning lift, 10 sets, deload. What is open: it reads the POOLED ACWR (`training_load.acwr`), while metrics.py:233-244 says lifting is governed by the resistance arm so that a pickleball spike does not ground the barbell; cardio would follow the conditioning arm. Two decisions wait on Rob, not one. (1) Which arm: the pooled ratio is not a neutral blend, since composite_load is WHOOP strain plus hevy_effort_kg/5000 (migration 0085) and about 85% of today's acute load is strain, so the midday gate already behaves close to conditioning-governed lifting, the case the metrics.py comment warns about. (2) Which threshold scale: the midday cutoffs 1.3 and 1.5 are the old coupled-ratio values, while the live gates moved to 1.5/1.8/2.0 on the uncoupled ratio (metrics.py:80-89), so swapping the arm alone and keeping 1.3 would block lifting below the point where the main gate starts capping. Original finding: Prompt-only conditions (workout_planner.py:3062, 3087, 3217-3222) use the pooled ACWR; no validator was found that enforces them.
- **D24 Pickleball 150 min.** RESOLVED 2026-12-15 as advisory, on one reason only: it is a heuristic (basis H) and finisher choice is coaching prose, not a safety gate. The 150 selects concurrent-training research in `ai/vault.py` and sets a Z2-only finisher in the skill. It is NOT covered by the conditioning ACWR: that is a ratio, so a steady 150+ minute week reads near 1.0 and fires nothing; above 1.3 it only adds a reason line and caps nothing; at 1.8 it forbids legs, which does not touch finisher intensity. The rule is active today (pickleball_min_7d 164) and only the skill enforces it. Original finding: Used in SKILL.md:116 and ai/vault.py:1019; no gate in metrics.py or the validator uses it.
- **D25 Competitive-load multiplier.** `pickleball_match_load` returns 1.25 (metrics.py:606) but grep found no caller outside its own definition.

## Counts

- Rules found: 68 (rows in section 1)
- Thresholds with no recorded origin: 45 (of 106 threshold rows in section 2)
- Disagreements: 25 (D1-D25)
