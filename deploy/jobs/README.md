# Unattended job definitions

`jobs/<job>.md` is the run prompt and `jobs/<job>.conf` sets `TOOLS` and `TURNS` for
`run-job.sh <job>`. On the host they live in `~/.config/shc/jobs/`.

## `lab`

`lab.md`, `lab.conf` and `../com.savage.shc-lab.plist` are copies of the files running
on the host (checked byte for byte on 2026-11-23), with the host's home directory
written as `__HOME__` (and the plist's user as `__USER__`). The cycle: one specialist
a day (date ordinal mod 4: 0 hypertrophy, 1 recovery, 2 conditioning, 3
metabolic), a blind methodologist, `run-all`, then a blind devil's advocate on
decisive results. The schedule is daily at 13:00, set 2026-12-01 by the subject,
replacing the Monday-only schedule of 2026-11-24; the run also reports the
experiment block scorer state. Vault reading is host-specific: the agents read a
read-only copy under `~/.config/shc/vault`, and the host has no literature search.

When the host copy changes, copy it back here with the same substitution so the repo
stays the source of truth.

## Install

`sync-claude-copies.sh` copies `jobs/` to the host only for files that are absent
there, then fills in `__HOME__`; `--force-jobs` overwrites the host's files. `imac.sh`
does not install the lab plist (its loop names labels explicitly), so changing the
host schedule stays a deliberate step.

## Heartbeat

`run-job.sh` posts `job-runner` notebook entries (`<job> job started`,
`<job> job finished exit N`) to the Lab notebook, best effort. A missing "started"
entry on a scheduled day means the job never reached the API check. A `lab` run in which
no specialist updated its agenda exits 3 and alerts the phone, even when Claude exited 0.

## `generate`

`generate.md` and `generate.conf` are the on-demand run behind the phone app's
"Generate workout + analysis" button (`POST /api/jobs/coach`): sync, a new plan and a
new daily report. It has no launchd plist. It reads the host's `coach.md` for the
planning rules, and `generate.conf` must list exactly the commands `generate.md` names.
