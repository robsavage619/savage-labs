# Rule registry design

Section 2 of [the engine plan](workout-engine-plan.md). Status: design, nothing built. Inputs: the three rule inventories in this folder.

## What exists today

- `decision.py` composes a record per plan revision with seven reason codes: `trial_protocol`, `protect_court_slot`, `hold_benchmark`, `gate_limit`, `weekly_volume_owed`, `time_window`, `cut_priority_retention`. Each cites positional fact IDs (`f1..fn`).
- The record stores one global `rule_version` (a constant, 1) and an always-empty `lab_refs`. It is saved as `plan_revisions.decision_json`.
- Facts from selflab priors, `cut_review` and `block_experiment` never enter the record.
- Of 266 inventoried rules, 129 thresholds carry no recorded origin. Fourteen coach and decision disagreements were found and the prompt-versus-code ones are now resolved in favor of the code.

## Scope of version 1

Register the seven reason codes only. They are the rules that change a decision the athlete sees, and they are the ones a revision already cites. Gate, volume and validator rules join later by adding entries, with no change to the mechanism.

## Entry shape

One frozen dataclass per rule in a new `training/rules.py`, defined next to the code that applies it:

| Field | Meaning |
| --- | --- |
| `code` | The reason code. Key of the registry. |
| `version` | Integer, bumped on any change to the claim, a threshold, the action or the fallback. |
| `basis` | `gate`, `population_evidence`, `personal_experiment` or `heuristic`. Mirrors the engine plan's authority table. |
| `claim` | One sentence: what the rule asserts. |
| `thresholds` | List of `{name, value, origin}`. Origin is `source`, `experiment`, `convention` or `none`. Each number is recorded separately. |
| `sources` | List of `{id, url, passage, population, outcome, status}`. Status is `unverified`, `verified` or `withdrawn`. |
| `applicability` | One sentence on why it transfers here, or why it only does indirectly. |
| `allowed_action` | What the rule may change. |
| `fallback` | The last defensible baseline when evidence is missing or withdrawn. |
| `reviewed_on` | Date of the last human review, or `None`. |

## What each accepted revision stores

The record gains a `rules` list: `[{code, version, content_hash, source_ids}]` for every rule that fired. `content_hash` is the hash of the entry's text at the time. A later edit to the registry changes the hash for new revisions and leaves stored ones untouched, so evidence updates cannot rewrite history. `lab_refs` is filled from `source_ids`. The global `rule_version` stays as the record-format marker.

## Enforcement

1. **Coverage test.** Every code `_reasons` can emit has a registry entry, and every entry has a code that is emitted. This fails the build when a rule is added without an entry.
2. **Evidence gate.** A rule whose basis is `population_evidence` may adjust a decision only when at least one source is `verified`. Otherwise the engine applies `fallback` and the record lists the gap under `unknowns`. Gate and heuristic rules are unaffected, so existing protections do not weaken.
3. **Withdrawal test.** Marking a source `withdrawn` removes its influence on new revisions and leaves stored revisions intact.
4. **Selflab priors.** The inventory found no "reviewed" state and a withdrawal that deletes the row. Version 1 does not change selflab. A prior enters a record as a `personal_experiment` fact only when its row is active, and the withdrawal test above covers it.

## First entries

| Code | Basis | Evidence to verify before the gate opens |
| --- | --- | --- |
| `hold_benchmark` | population_evidence | Nunes et al., 2021 (order and strength). Review load, volume and effort separately. |
| `cut_priority_retention` | population_evidence | Murphy and Koehler, 2022. Stable lifts alone do not establish muscle retention. |
| `protect_court_slot` | heuristic | Schumann et al., 2022 supports a direction only. The 150-minute figure is a convention. |
| `gate_limit` | gate | None. Physiological thresholds are reviewed separately. |
| `trial_protocol` | personal_experiment | The active experiment and its stored interval. |
| `weekly_volume_owed` | heuristic | None recorded. |
| `time_window` | heuristic | None recorded. The 45-minute cutoff is duplicated in `decision.py` and should become one constant. |

Until each paper's full text is read, its entry stays `unverified` and the fallback applies.

## Build order

1. `rules.py` with the seven entries, all sources `unverified`, plus the coverage test. No behavior change.
2. The `rules` list in the record and `lab_refs` filled. Stored revisions still read. Old ones simply have no `rules`.
3. The evidence gate and its tests.
4. Full-text review of the three papers, flipping `unverified` to `verified` or `withdrawn` with a passage cited.

Steps 1 and 2 are mechanical. Step 4 needs a person to read the papers.

## Decisions for Rob

1. Is version 1 limited to the seven reason codes? Recommended: yes.
2. Should an unverified evidence rule silently fall back, or should the plan also say so? Recommended: record the gap in `unknowns` and show it.
3. Who reads the three papers, you or a review agent with your sign-off on each verdict? Recommended: an agent drafts, you approve.
