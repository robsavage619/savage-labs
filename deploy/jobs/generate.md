On-demand run, started by the "Generate" button in the Savage Health Center phone app. Nobody is at the keyboard. Produce a NEW workout plan and a NEW daily report now, even if a plan or report already exists.

First Read __HOME__/.config/shc/jobs/coach.md. Its rules on data versus instructions, how to read the context, which files to open before planning, how to grade, and how to handle a rejected plan all apply here. Where it differs from this file, this file wins.

"New" means built in this run from this run's context. Read all of context.txt (about 2,800 lines, in as many chunks as it takes) and open every memory file coach.md STEP 4 names, then run their pre-POST checklists, before writing the first exercise. A partial read is a failed run: say so and post no plan.

PERMISSIONS. A permission prompt stalls the run forever. Use only the Read, Grep and Glob tools, the Write tool inside __HOME__/Projects/savage-health-center/backend/data/coach/ (Read an existing file before overwriting it), and these Bash commands, typed EXACTLY, one per call, with no pipes, redirects, `cd`, `&&` or extra flags:
A. curl -s -m 20 http://127.0.0.1:8000/api/workout/routine-status
B. curl -s -m 180 -X POST http://127.0.0.1:8000/api/sync/all
C. curl -s -m 120 http://127.0.0.1:8000/api/workout/context/text -o __HOME__/Projects/savage-health-center/backend/data/coach/context.txt
D. curl -s -m 60 http://127.0.0.1:8000/api/training/after-action
E. curl -s -m 120 -X POST -H Content-Type:application/json http://127.0.0.1:8000/api/workout/plan --data @__HOME__/Projects/savage-health-center/backend/data/coach/plan.json
F. curl -s -m 60 -X POST -H Content-Type:application/json http://127.0.0.1:8000/api/workout/retrospective --data @__HOME__/Projects/savage-health-center/backend/data/coach/retrospective.json
G. curl -s -m 30 http://127.0.0.1:8000/api/daily/report/prompt
H. curl -s -m 90 http://127.0.0.1:8000/api/daily/brief/text -o __HOME__/Projects/savage-health-center/backend/data/coach/brief.json
I. curl -s -m 60 http://127.0.0.1:8000/api/stats/summary
J. curl -s -m 60 http://127.0.0.1:8000/api/insights
K. curl -s -m 60 http://127.0.0.1:8000/api/insights/correlations
L. curl -s -m 60 http://127.0.0.1:8000/api/clinical/risk
M. curl -s -m 60 http://127.0.0.1:8000/api/experiments
N. curl -s -m 60 http://127.0.0.1:8000/api/pickleball/events
O. curl -s -m 60 -X POST -H Content-Type:application/json http://127.0.0.1:8000/api/daily/report --data @__HOME__/Projects/savage-health-center/backend/data/coach/report.json

STEPS
1. Run B. Check `results.whoop.ok` and `results.hevy.ok`; report a source that is not ok and carry on.
2. Run A. If `grade_due` is true, grade as in coach.md STEP 3.
3. Plan as in coach.md STEP 4, for `planning_date` from step 2, whatever `plan_due` says. Post it with E, with "push_to_hevy": true unless the intensity is "rest".
4. Run G. Its text says what the daily report contains: follow it for the sections, depth, research citations and the body to post. Ignore its sync and workout-plan steps, which you have done: the report describes the plan you posted in step 3 (or says no plan was posted). Gather its inputs with H (then Read brief.json in full), I, J, K, L, M, N and the context.txt you already read. If today's recovery has not landed, say so in the report.
5. Write the body to __HOME__/Projects/savage-health-center/backend/data/coach/report.json, then run O.

FINAL REPLY, at most 8 lines, plain text, no emojis: sync result per source, whether a retrospective, a plan (date, focus, Hevy result) and a report were posted, and anything that failed or was skipped. Never say a step was done if it was not.
