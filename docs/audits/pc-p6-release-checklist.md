# Release checklist (P6)

Run in order. A partial run is never green. A Git push is not a deployment.

## Automated

```sh
cd backend
python -m shc.release_check        # prefixes, fresh and upgrade databases, router registration
uv run ruff format --check src tests
uv run ruff check src tests
uv run pyright
PYTHONPATH="$PWD/src" uv run pytest -q
cd ../frontend
npm run lint
./node_modules/.bin/tsc --noEmit
```

Record any baseline failure by name before starting; do not call the run green with failures left.

## By hand

1. Today, Training, Recovery, Lab and the phone path at 390 and 1440 px: text zoom, keyboard order, 44 px targets, freshness, deep links, empty and error states, reduced motion.
2. Report, briefing, schedule, final loads and rendered UI agree for one accepted plan.
3. No private content in telemetry or logs.
4. Compare one request's query count and latency with the baseline; no per-exercise full-history reads; optional enrichment has a bounded timeout.
5. Scheduled retries do not duplicate work or questions (re-run an import twice: row counts unchanged).

## Host (only with Rob's approval)

1. Read the highest applied `schema_version` on the iMac before choosing a migration number.
2. Reconcile changed tracked prompts with the host copies; back up affected files privately; never force-overwrite all jobs; verify installed contents afterward.
3. Deploy with `deploy/imac.sh`. If the host cannot be verified, report "local only".

## Shadow to enabled

- One versioned mode: existing, shadow, enabled. In shadow the approved planner stays authoritative; candidate decisions write only private evaluation records.
- At least 14 days and 6 eligible lifting sessions, including a changed-schedule case or replay fixture. A usability minimum, not statistical validation.
- Zero unresolved hard failures, a passing offline evaluation, a reviewed difference report, and Rob's explicit enable action.
- A model's own grade never approves its output (`coach_rubric.approve` refuses).

## Rollback

Mode back to existing, stop new research intake, restore previous tracked prompt versions, keep evidence history. Never reinstate a known unsafe post-validation transformation. Use a new conventional commit; never amend a pushed one.
