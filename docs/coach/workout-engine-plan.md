# Workout engine plan | Evidence and release criteria

Proposed 2026-12-13 · Baseline ed9baac · No change to live coaching

**Goal.** Preserve strength and size during a cut while keeping priority court sessions productive. A shorter session, a canceled day or incomplete data should change the recommendation in a predictable way. Every consequential choice should be traceable to the inputs, the rule and the limits of the evidence.

The baseline review returned 269 passes and 12 strict expected failures in the focused backend suite. Those 12 cases exercise parts of the decision process. They do not measure the quality of 12 complete workouts.

## 1. Fix the paths that can contradict today's constraints

Start with failing regression tests. Ship these corrections before changing training policy.

| Path | Change | Proof |
| --- | --- | --- |
| Availability in training/decision_build.py | Distinguish unknown time from an explicit zero. Use the same availability interpretation in the schedule, planner context, acceptance and preview. Show a cancellation even when the proposed day has no session. | Replay unknown, 0, 30 and 75 minutes. Unknown is labeled as a default. Zero offers no gym workout. A canceled accepted session appears as a proposed removal and stays in history. |
| Variant acceptance in api/routers/decisions.py | Reuse the normal final validation path after trimming. Refresh DailyState, restrictions, availability and revision before saving. Reject a stale proposal with the reason and offer a fresh preview. | Change the gate or cancel the slot after preview. Acceptance writes no new plan or delivery. An unchanged valid proposal saves one local revision. |
| Evidence in training/decision.py | Rebuild the shortened decision from the final exercises and adopted time. Keep the original record intact. Distinguish the chosen duration from the original calendar window. | A 75-to-30-minute change shows 30 in the new decision, cited duration fact, briefing and UI. No duplicate reason or reference to a removed exercise. |

## 2. Review the science behind each rule

Inventory every rule that changes whether to train, the session day, exercise, order, sets, load, effort, rest, progression, deload or conditioning. Include prompt-only instructions and defaults. Compare the prompt, deterministic code and validator side by side. Flag disagreements for review before promoting the rule.

Reuse the decision record, the exercise_science citations behind evidence_menu, and the active personal priors in selflab. Keep one versioned entry per rule near its definition. Store the rule version and supporting fact IDs with each accepted revision so that a later evidence update cannot rewrite history.

For each entry capture the exact claim, population, intervention, comparator, outcome, time horizon, effect and uncertainty where reported, source link and passage or table, review date, applicability here, action allowed and fallback. Record the origin of **each numerical threshold** separately. A paper supporting a direction does not establish the size of a change.

| Basis | Authority |
| --- | --- |
| DailyState gate, documented restriction or availability | Constrains the feasible choices. Preserve existing override boundaries and audit trail. Review the scientific basis of physiological thresholds separately. |
| Reviewed population evidence | Guides the default within those constraints. Check full text, study quality, consistency and relevance to trained adults and the intended outcome. |
| Personal experiment | Apply an active, reviewed effect only to the tested outcome and conditions. Retain its interval and design. Test that withdrawal removes its influence. |
| Observation, preference or coaching heuristic | Label the origin. Use for ranking or a reversible trial. Never present a correlation as causal or an operational cutoff as a biological limit. |

A missing, withdrawn or mismatched citation blocks the proposed evidence-based adjustment. Retain the last defensible baseline and expose the gap. If essential safety inputs are missing, withhold the affected prescription. The model may explain approved decisions using supplied facts and sources only. Fall back to the deterministic explanation on unsupported claims.

### First evidence reviews

These are starting sources for review. Full-text verification and applicability review precede any policy change.

| Decision | Evidence and limit | Test |
| --- | --- | --- |
| Strength and size during a cut | [Murphy and Koehler, 2022](https://pubmed.ncbi.nlm.nih.gov/34623696/) found impaired lean-mass gains under energy deficiency with no statistically significant difference in strength gains. Stable lifts alone cannot establish muscle retention. | Weight falls, lifts hold, waist data are sparse. Report strength separately, leave body composition uncertain and avoid automatic extra sets. |
| Exercise order and dose | [Nunes et al., 2021](https://pubmed.ncbi.nlm.nih.gov/32077380/) found larger strength gains for exercises trained early. Review load, volume and effort separately against the [2026 ACSM overview](https://pmc.ncbi.nlm.nih.gov/articles/PMC12965823/). Neither establishes this athlete's exact weekly target. | Shorten the session. Keep the feasible priority lift early, explain omissions and show any weekly shortfall. Check a substitution against the movement actually selected. |
| Court load and lower-body power | [Schumann et al., 2022](https://pmc.ncbi.nlm.nih.gov/articles/PMC8891239/) found greater interference with explosive strength in same-session concurrent training. Transfer to next-day pickleball is indirect. | Compare otherwise identical weeks with a fixed match, a flexible match and missing court data. Treat a 150-minute cutoff as a heuristic. Never infer intensity from minutes alone. |
| Readiness and progression | [Local evaluation](../evaluation.md) reports little predictive signal for subsequent volume-load. That outcome cannot validate an injury prediction or a specific readiness cutoff. | Hold all other inputs fixed and vary one wearable signal. Trace each change to an approved gate or rule. Preserve existing protections while testing proposed changes in shadow. |

**Example explanation.** “You have 30 minutes and a fixed match tomorrow. I kept the benchmark press first and dropped the optional accessories. Early placement favors strength practice. Protecting tomorrow’s match is a scheduling choice. Court intensity is unknown.” The expanded view should show the calendar facts, order study, omitted work and next feasible slot, or say none is available.

## 3. Test the complete decision

1. Triage all 12 cases in tests/test_coach_producer.py. Assign each mismatch to missing behavior, missing database context or an incorrect expectation. Record the rationale for any fixture correction. Keep the original assertion until its replacement tests the same intent.
2. Seed isolated DuckDB histories for trends, court exposure, plan matching, substitutions and reply screening. Run the production path through context, proposed workout, validation, saved revision and rendered explanation. Include recorded model outputs and an unavailable-model case. Never write to live plans or Hevy during replay.
3. For each prohibited behavior inject an example that must fail. Remove a citation, swap the supported outcome, withdraw a prior, change a gate and invent a court intensity. A missing output cannot count as a successful prohibition check.
4. Blindly compare paired baseline and candidate workouts on feasibility, protected work, effort, court tradeoffs and accuracy of the explanation. Record disagreements and use independent human review for disputed judgments. A model cannot approve itself.

**Exit criteria.** All 12 scenarios pass on meaningful assertions without expected failures. Every decision-changing rule has a reviewed basis or explicit policy label. No unsupported scientific claim, gate violation, stale acceptance or silent omission survives the test set.

## 4. Prove the weekly scheduler earns control

Keep the current planner authoritative. Follow the [release checklist](../audits/pc-p6-release-checklist.md) for at least 14 days and six eligible lifting sessions, including a schedule change. Compare both planners on the same dated inputs, using only information available then. Report infeasible sessions, missed protected sets, unplaced volume and conflicts with fixed matches. Review every difference. Shadow plans have no observed training outcomes.

Before enabling, require the offline exit criteria, zero unresolved hard failures, a reviewed comparison and explicit approval. If a hard failure appears, return to the existing planner with the validation fixes retained. Preserve revisions and evidence history.

## 5. Check outcomes after adoption

Use four to six weeks as the first review window. Predefine comparable lifts, phase, baseline period, meaningful regression margins and minimum observations before looking at results. Extend observation when coverage is insufficient.

- **Primary** — Track benchmark performance at comparable effort and completion of priority court sessions. Record court quality separately when reported. Flag substitutions and schedule changes.
- **Calibration** — Report signed and absolute RPE error, share within 0.5, matched over eligible prescriptions and reasons for unmatched records. Compare against a freshly computed baseline using identical matching rules.
- **Feasibility** — Report actual versus planned duration, skipped protected sets, overrides and substitutions with denominators. Separate canceled opportunities from failed execution.
- **Interpretation** — Publish uncertainty and missingness. Review adverse changes individually. Keep, revise or withdraw one rule at a time. Use a preregistered personal experiment for causal questions where feasible. A short observational review can identify problems but cannot establish causality.
