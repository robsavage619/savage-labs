# Host job audit (read-only), 2026-12-12

Host: iMac, `~/.config/shc` and `/Library/LaunchDaemons`. Method: one read-only SSH
(`ls`, `cat`, `shasum`, `launchctl print`), repo copies compared after substituting
`__HOME__` and `__USER__`. Nothing on the host was edited, backed up or run. The raw
dump is `backend/data/coach/host-audit.txt` (gitignored).

## 1. Which files differ

| File | Repo vs host |
|---|---|
| `jobs/generate.md`, `jobs/generate.conf` | identical (sha256, 2026-12-03 install) |
| `jobs/lab.md`, `jobs/lab.conf` | identical |
| `run-job.sh` | identical |
| `agents/research-{conditioning,devils-advocate,hypertrophy,metabolic,methodologist,recovery}.md` | all six identical to `.claude/agents/` |
| `com.savage.shc-lab.plist` | identical text to the host LaunchDaemon |
| `jobs/coach.md`, `jobs/coach.conf` | **host-only**, not in the repo |
| `jobs/coach.md.bak`, `lab.md.bak-*` (3) | host-only backups, not live |

No drift between repo and host for anything the repo tracks. The risk is the opposite:
the prompt that decides the plan, `coach.md`, exists only on the host.

Not audited (host copies exist, not in this dump): `~/.config/shc/memory/*` and
`~/.config/shc/shc-workout/SKILL.md`, both named by `coach.md` STEP 4. Read them next;
`project_training_goal.md` is the one that matters (section 2).

## 2. Hardcoded goals per prompt

| Prompt | Goal it carries | Cut-compatible? |
|---|---|---|
| `coach.md` STEP 4 | "the training goal is hypertrophy-primary per project_training_goal.md"; makes the memory file win over the skill | No: build only |
| `generate.md` | none of its own; defers to `coach.md` ("its rules … all apply") and its STEP 4 memory list | Inherits coach.md |
| `lab.md` | none; rotation hypertrophy/recovery/conditioning/metabolic by date ordinal mod 4 | Yes, but see note below |
| research-hypertrophy | "Building muscle is the subject's first goal"; hierarchy lines 21-27 | No |
| research-metabolic | "Strict body recomposition is the subject's second goal: losing fat while the hypertrophy work adds muscle" | Partly: fat loss is named, but as a by-product of hypertrophy |
| research-conditioning | "Cardio supports the goal here; it does not lead it" | No: Performance Cut treats conditioning as something to retain |
| research-recovery | HRV and sleep are mediators of "whether training builds muscle and supports recomposition" | No |
| methodologist, devil's advocate | no goal text | Yes |

The four specialists share one block (lines 21-27): `1. Build muscle, with biceps and
glutes as the emphasis. 2. Strict body recomposition. 3. Cardio as support.` followed by
"HRV, sleep and resting heart rate are mediators … Pickleball is load to account for,
never a performance goal." That last sentence also conflicts with a plan that retains
court play.

`lab.md` note: the day-of-week rotation is fixed, so under Performance Cut the
conditioning specialist works one day in four regardless of phase. Acceptable; flag only.

The daily report's goal is not in a host file: `report.py` `_BUILD_GOAL` is served by
`GET /api/daily/report/prompt`, which `generate.md` step 4 follows. That is a repo
change (P0), not a host one.

## 3. Where generate.md reaches host-only files

1. `__HOME__/.config/shc/jobs/coach.md` (line 3): "First Read …coach.md. Its rules … all
   apply here. Where it differs from this file, this file wins."
2. "every memory file coach.md STEP 4 names" → host `~/.config/shc/memory/*`
   (`project_training_goal.md`, `feedback_program_the_rotation.md`,
   `feedback_workout_plan_length.md`, `feedback_snap_prescribed_weight_to_logged_notches.md`,
   plus the repo `CLAUDE.md` "Before POSTing" memory list).
3. Through coach.md STEP 4: `~/.config/shc/shc-workout/SKILL.md` (plan JSON shape).
4. Through coach.md STEP 3: `docs/coach/retrospective-prompt.md` (exists in the repo).

`coach.md` STEP 3 changed from the `.bak`: the `.bak` points at
`frontend/components/post-workout-panel.tsx`, the live file at the doc above.

## 4. Schedule as installed (all LaunchDaemons, user `rob.savage`)

| Job | Times (local) | State at audit |
|---|---|---|
| `shc-coach` | 07:30, 09:30, 11:30, 19:30 | not running, 119 runs, last exit 0 |
| `shc-lab` | 13:00 daily | **running at audit time**, 11 runs, last exit 0 |
| `shc-sync` | 07:00, 13:00, 18:00, 22:00 (`scripts/sync-shc.sh`) | not inspected further |
| `shc-api` | KeepAlive | up |
| `shc-web` | not inspected | |
| `generate` | no plist; on demand via `POST /api/jobs/coach` | |

`imac.sh` does not install the lab plist, so schedule changes stay a deliberate step.
The lab and coach runs can overlap on the sync and API (13:00 sync and lab together).

## 5. Proposed text changes (not applied)

Principle: the prompts should not state a goal. They should read the phase and the
objective summary the engine already produces (P0 item 3), so build and cut share one
text. Replace phrases below; keep the rest of each file.

### coach.md STEP 4 (host file; also add it to `deploy/jobs/coach.md` with `__HOME__`)

Replace
> the training goal is hypertrophy-primary per project_training_goal.md

with
> the training objective is the OBJECTIVE section of the context text, not
> project_training_goal.md, which describes the build phase only. In a Performance Cut
> the order is: safety gates and active protocol constraints; retention of the important
> lifts and conditioning during gradual fat loss; then discretionary hypertrophy. Do not
> add volume to chase hypertrophy on a cut unless the context says a muscle is below its
> maintenance floor.

Also update the host memory copy `project_training_goal.md` to say "build phase" at the
top (not read in this audit).

### generate.md

Line 3 stays, with one added sentence after "all apply here":
> The objective for this run is the one in the context text; ignore any goal wording in
> coach.md or the memory files that disagrees with it.

Step 3: "Plan as in coach.md STEP 4" → add "for the phase named in the context text".

### research-{hypertrophy,recovery,conditioning,metabolic}.md (lines 8 and 21-27)

Replace the hierarchy block with
> The subject's phase is in `GET /api/training/phase` (build or cut). Rank every question
> by how it serves the active phase:
> - Build: 1. Build muscle, biceps and glutes first. 2. Strict body recomposition.
>   3. Cardio as support.
> - Performance Cut: 1. Keep the important lifts and the court-ready conditioning while
>   weight falls gradually. 2. Protect recovery and safety gates. 3. Hypertrophy only
>   where it is cheap.

and replace "Pickleball is load to account for, never a performance goal" with
"Pickleball is load to account for; treat court minutes as an input, and a performance
goal only where the subject has set one."

Line 8 intros: hypertrophy "first goal" → "builds muscle in the build phase and is
the retention specialist in a cut"; conditioning "Cardio supports the goal here; it does
not lead it" → "In a cut, conditioning is something to retain, not only support."

### lab.md

No goal text to change. Optional one line in step 2's brief:
"Read GET /api/training/phase first; your role file ranks questions by that phase."

## 6. Deploy-time notes

- `sync-claude-copies.sh` only installs files the host lacks; changed prompts need
  `--force-jobs` and, for `.claude/agents/`, whatever copy step feeds
  `~/.config/shc/agents`. Take a backup of the host's `jobs/` before forcing it (not done
  here, per instructions).
- Install `coach.md` and `coach.conf` into `deploy/jobs/` before the first force, or
  `--force-jobs` leaves them untouched but the repo stops being the source of truth for
  the plan prompt.
- A lab run was in progress at audit time; deploy outside 13:00-14:00.
