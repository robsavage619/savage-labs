# STRIDE milestone 5 wiring (Planning and routines)

New files only:

- `backend/src/shc/stride/planning.py`, `routines.py`, `drafts.py`
- `backend/src/shc/api/routers/stride_plan.py`
- `backend/tests/test_stride_m5_25_30_plan.py` (25, 30), `test_stride_m5_26_drafts.py` (26), `test_stride_m5_27_29_routines.py` (27-29), `test_stride_m5_plan_api.py` (router)
- `frontend/app/stride/_components/routines-run.ts`, `routines-palette.tsx`, `routines-drafts.tsx`, `plan-day.tsx`

No existing stride file was edited. Three mount lines are needed:

## 1. Register the router (where `stride_local` is registered, `backend/src/shc/api/main.py`)

```python
from shc.api.routers import stride_plan   # add to the routers import
app.include_router(stride_plan.router, prefix="/api")
```

Routes: `GET /stride/plan`, `POST /stride/plan/apply`, `POST /stride/plan/undo` (the two POSTs use `stride_local.require_session`, the same token as other STRIDE writes), `GET /stride/routines`, `GET /stride/routines/{id}?person_id=&query=&audience=`, `GET /stride/audience-drafts/{audience}?person=`. It uses `/audience-drafts` because `PUT /stride/drafts/{ident}` already belongs to local drafts.

## 2. Commands button: `frontend/app/stride/_components/shell.tsx`

```tsx
import { RoutinesPalette } from "./routines-palette";
// inside <div className="st-header-tools">, before the Focus button:
<RoutinesPalette />
```

It renders the button, the `/` shortcut (ignored inside inputs, textareas, selects and contenteditable), the filter list and the shared result dialog. The page must be inside the app's React Query provider (the other STRIDE pages already are).

## 3. Contextual controls and panels

```tsx
import { RoutineButton } from "../_components/routines-palette";
import { PlanMyDay } from "../_components/plan-day";
import { RoutinesDrafts } from "../_components/routines-drafts";

<RoutineButton id="morning" label="Start day" />           // Today header
<RoutineButton id="catchup" label="Since you last checked" /> // Today, since panel
<RoutineButton id="shutdown" label="Close the day" />       // Today
<RoutineButton id="unblock" label="Needs me" />             // Delivery
<RoutineButton id="promises" label="Review" />              // Promises
<RoutineButton id="standup" label="Standup" />              // Meetings
<RoutineButton id="prep" label="Prepare" params={{ query: "Alex" }} /> // Meetings
<RoutineButton id="weekly" label="Weekly update" />         // Ask
<RoutineButton id="retro" label="Retrospective" />          // Delivery
<PlanMyDay />                                                // Today, under Your day (id plan-my-day)
<RoutinesDrafts />                                           // Ask Stride
```

Palette and every `RoutineButton` call `openRoutine`, which runs the one handler `runRoutine` and shows one dialog, so scope and result are identical. Escape closes the dialog and returns focus to the control that opened it.

## Notes

- All data is the fictional fixture at the frozen clock; every response and dialog says "Sample data · fictional · not live".
- Plan state (tasks, applied batches) is in-process demo state; `stride_plan.reset_demo()` restores it. Apply and undo never touch Outlook (`outlook_changed: false`).
- Undo restores only the planned slots a batch wrote. Concurrent edits to a task's title, deadline or estimate are kept; if the slots were changed by someone else the task is left alone and reported.
- The sample directory adds two fictional people named Alex (`EXTRA_PEOPLE` in `routines.py`); `/prep Alex` requires a choice before any personal context loads.
- `/weekly` and `/retro` take no baseline offline, so they return `no_history`, a current snapshot and the coverage gaps.
- Drafts keep an allow-list of fact kinds per audience and drop private notes and the resume note before generating; the log line carries counts only.
- Not covered by tests here: Escape focus return and keyboard navigation in the palette (need a browser run).
