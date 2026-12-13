# P4 Lab prompt changes (proposal)

Status 2026-12-12. Only `deploy/jobs/lab.md` is changed in the repo, and it is not
committed. The six `.claude/agents/research-*.md` files below are a proposal: nothing is
applied to them, and nothing was applied to the iMac copies. `deploy/imac.sh` and
`sync-claude-copies.sh` install both sets, so applying this doc is a repo edit plus a deploy.

## Applied: `deploy/jobs/lab.md`

Four edits, no change to the daily rotation (hypertrophy, recovery, conditioning,
metabolic), the agenda limits, the blind methodologist, the devil's advocate, or step 5's
verification.

1. **Step 2, specialist brief.** Before any new exploratory lead the specialist reads its own
   queue: `GET /api/research/coach-questions?owner=<role>&state=queued`. It claims one top
   eligible item (`/claim`, 409 means re-read once and move on) and posts exactly one reply
   (`/answer`) with the schema the backend validates (`question_id`, `version`, `kind`,
   `source_ids`, `eligible_n`, `exclusions`, `estimate`, `valid_dates`, `limitations`,
   `missing_fields`, `allowable_action`, `review_date`). A rejected reply is not resent. If it
   cannot answer it replies `blocked` naming the missing fields. A new association goes through
   the normal Tier 2 path, not a one-off query, and a repeat of the same rows is not
   replication. The reply never states the coach's preferred outcome.
2. **Step 3, methodologist.** One sentence: coach questions, candidate actions and the
   coach's preferred outcome are not inputs, and `/api/research/coach-questions` is not read.
   Its existing allowed-read list already omits it, so this makes the blinding explicit.
3. **Step 4.5, devil's advocate.** The pass-only list gains "or anything from the coach-question
   queue".
4. **Step 5, report.** Verify `GET /api/research/coach-questions?state=queued`; any question
   older than 8 days (two turns of its owner on the four-day rotation) is reported as
   unclaimed with owner and id. The report names the claimed question, its new state and reply
   kind or blocked reason.

Limits: the "unclaimed after two turns" flag lives in the report text, not in code. A
queue-age check in `coach_questions.py` would be sturdier, but that file belongs to the
research chat. Reply content is validated by the backend; the prompt only tells the specialist
what shape to send.

## Proposed, not applied: the four specialist files

Same paragraph in each of `research-hypertrophy.md`, `research-recovery.md`,
`research-conditioning.md`, `research-metabolic.md`, as a new section after
"Read before you think" (numbered item 4 of that section would also work):

```diff
@@ ## Read before you think
 3. `features` (in the brief) and `GET /api/research/custom-features` list what can be measured, its coverage, and whether it has gone quiet.
+
+## The coach's queue
+
+The coach app can hand you a structured question about a decision it is about to make. Check `GET /api/research/coach-questions?owner=<your role>&state=queued` before choosing a new exploratory lead; only questions addressed to your exact role are yours. Claim one (the top eligible: earliest review date, then oldest) and post one reply, or a `blocked` reply that names the missing fields.
+
+- A fact is answered from verified records and cites them as `kind:id` references. The backend resolves them and recomputes every objective number; your free text is stored as unverified and never becomes a decision fact.
+- A new association is not answered from a query. Open it as a Tier 2 question (spec, eligibility, outcome window, comparator, confounders, power, independent review) and reply `inconclusive` or `descriptive` with the slug. Repeating an analysis of the same rows is not replication. Keep retrospective labels, signed effects, units, intervals, n, nulls and the challenge severity.
+- Name what you do not know: `eligible_n`, `exclusions`, `limitations`, `missing_fields`, `review_date`. Missing records are not negative evidence, and absent court rows are not zero exercise.
+- Never state what the coach expects, and never lean toward an action. `allowable_action` is a candidate action key or `none`.
+- Your reply cannot change a plan, a preference, a gate, or medication. Only Rob's approval of a proposal does, through the coach, and a declined proposal stays closed.
```

Owner routing the backend uses (conservative defaults, named constants, not physiology):

| Trigger | Owner |
|---|---|
| Same benchmark skipped or replaced on 2 of its last 3 verified prescriptions | hypertrophy |
| 2 comparable declines beyond personal noise, or repeated forecast misses with a defined endpoint | recovery |
| Court or aerobic exposure differs from the accepted plan on two complete weeks, or no conditioning benchmark | conditioning |
| Weight data do not support the requested trend, or waist and weight disagree | metabolic |
| A weekly target unplaceable in two complete weeks | hypertrophy |

Role-specific lines worth adding, one each:

- **hypertrophy:** a substitution question is about alias, availability, order and tolerance. Offer a reversible substitution preference, never carry load between different machines.
- **recovery:** compare effort, timing, cumulative exposure and recovery; return explanations with denominators; never an automatic cut, diagnosis or gate relaxation.
- **conditioning:** check coverage first; look for a repeatable existing submaximal assessment; a missing court row is a data problem, not zero exercise.
- **metabolic:** reconcile sources, units and measurement dates; at most one minimal measurement request; no meal target, no medical inference.

## Proposed, not applied: methodologist and devil's advocate

`research-methodologist.md` and `research-devils-advocate.md` need no new capability. Add one
line to each "Hard rules" (or the blind-review section): "Coach questions and the coach's
preferred outcome are never yours to read or to be told. If one appears in your input, say so
and review the design without it."

## Not changed

Rotation order and cadence, agenda limits, runner permissions, the number of agents, and the
one-formal-question-per-cycle caps. No agent can edit the plan: the reply route accepts
structured fields only.
