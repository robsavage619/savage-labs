"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { api, type ScheduleKind, type SchedulePreview, type SchedulePreviewRequest } from "@/lib/api";
import { Eyebrow } from "@/components/ui/metric";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const KINDS: ScheduleKind[] = ["lift", "court", "cardio", "sleep_opportunity", "mobility"];
const MAX_SLOTS = 12;
const OBJECTIVES = [
  "lift_days",
  "lift_minutes",
  "court_minutes",
  "cardio_minutes",
  "sleep_opportunity_minutes",
  "mobility_minutes",
  "free_minutes",
] as const;
const DEFAULT_OBJECTIVES: string[] = ["lift_days", "court_minutes", "free_minutes"];

interface SlotDraft {
  id: string;
  day: number;
  kind: ScheduleKind;
  minutes: number;
}

// Pacific Monday on or after today, so the default week is always valid.
function nextMonday(): string {
  const today = new Date(new Date().toLocaleString("en-US", { timeZone: "America/Los_Angeles" }));
  today.setHours(12, 0, 0, 0);
  today.setDate(today.getDate() + ((8 - today.getDay()) % 7));
  const p = (n: number) => String(n).padStart(2, "0");
  return `${today.getFullYear()}-${p(today.getMonth() + 1)}-${p(today.getDate())}`;
}

const label = (k: string) => k.replace(/_/g, " ");
const clamp = (v: string) => Math.max(0, Math.min(1440, Math.trunc(Number(v) || 0)));
const field = "bg-transparent border border-[var(--hairline)] rounded px-2 py-1 text-[12px] tabular-nums";

export function LabScenarios() {
  const [weekStart, setWeekStart] = useState(nextMonday);
  const [avail, setAvail] = useState<number[]>([60, 60, 60, 60, 60, 120, 120]);
  const [locked, setLocked] = useState<number[]>(Array(7).fill(0));
  const [slots, setSlots] = useState<SlotDraft[]>([]);
  const [objectives, setObjectives] = useState<string[]>(DEFAULT_OBJECTIVES);
  const [extraDay, setExtraDay] = useState<number | null>(null);
  const [extraIds, setExtraIds] = useState<string[]>([]);

  const run = useMutation<SchedulePreview, Error, SchedulePreviewRequest>({
    mutationFn: api.schedulePreview,
  });

  const setAt = (arr: number[], set: (a: number[]) => void, i: number, v: string) =>
    set(arr.map((x, j) => (j === i ? clamp(v) : x)));

  const addSlot = () => {
    if (slots.length >= MAX_SLOTS) return;
    let n = slots.length + 1;
    while (slots.some((s) => s.id === `s${n}`)) n += 1;
    setSlots([...slots, { id: `s${n}`, day: 0, kind: "lift", minutes: 45 }]);
  };
  const patchSlot = (i: number, p: Partial<SlotDraft>) =>
    setSlots(slots.map((s, j) => (j === i ? { ...s, ...p } : s)));

  const submit = () => {
    const body: SchedulePreviewRequest = {
      week_start: weekStart,
      available_minutes: avail,
      locked_minutes: locked,
      optional_slots: slots.map((s) => ({ id: s.id, day: s.day, kind: s.kind, minutes: s.minutes })),
      objectives,
    };
    if (extraDay !== null && extraIds.length > 0) {
      body.one_more_hour = { day: extraDay, candidate_slot_ids: extraIds };
    }
    run.mutate(body);
  };

  const toggle = (list: string[], set: (l: string[]) => void, k: string) =>
    set(list.includes(k) ? list.filter((x) => x !== k) : [...list, k]);

  const out = run.data;

  return (
    <div className="shc-card shc-enter p-6">
      <Eyebrow>Scenarios · Week</Eyebrow>
      <p className="text-[10.5px] text-[var(--text-dim)] mt-0.5">
        Which optional sessions fit your minute budget. Time accounting only: no gain, injury, recovery or sleep
        estimate, and nothing is sent to Hevy. Future sessions are provisional until day-of validation.
      </p>

      <div className="mt-4 flex flex-wrap items-center gap-3 text-[12px]">
        <label className="flex items-center gap-2">
          Week starting (Monday)
          <input type="date" className={field} value={weekStart} onChange={(e) => setWeekStart(e.target.value)} />
        </label>
      </div>

      <div className="mt-4 overflow-x-auto">
        <table aria-label="Daily minute budget" className="text-[12px] border-collapse">
          <thead>
            <tr>
              <th scope="col" className="text-left font-normal pr-3 opacity-70">Minutes</th>
              {DAYS.map((d) => (
                <th key={d} scope="col" className="font-normal px-1 opacity-70">{d}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {(
              [
                ["Available", avail, setAvail],
                ["Locked", locked, setLocked],
              ] as const
            ).map(([name, arr, set]) => (
              <tr key={name}>
                <th scope="row" className="text-left font-normal pr-3">{name}</th>
                {DAYS.map((d, i) => (
                  <td key={d} className="px-1 py-0.5">
                    <input
                      type="number"
                      min={0}
                      max={1440}
                      aria-label={`${name} minutes ${d}`}
                      className={`${field} w-16`}
                      value={arr[i]}
                      onChange={(e) => setAt(arr, set, i, e.target.value)}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        <p className="text-[10.5px] text-[var(--text-dim)] mt-1">
          Locked minutes are fixed commitments inside the available budget, not sleep already taken.
        </p>
      </div>

      <fieldset className="mt-5">
        <legend className="text-[12px] mb-2">Optional slots ({slots.length}/{MAX_SLOTS})</legend>
        {slots.length === 0 && <p className="text-[12px] text-[var(--text-dim)]">No slots yet. Add one to compare options.</p>}
        <ul className="space-y-2">
          {slots.map((s, i) => (
            <li key={s.id} className="flex flex-wrap items-center gap-2 text-[12px]">
              <span className="tabular-nums w-8">{s.id}</span>
              <select aria-label={`${s.id} day`} className={field} value={s.day} onChange={(e) => patchSlot(i, { day: Number(e.target.value) })}>
                {DAYS.map((d, j) => (
                  <option key={d} value={j}>{d}</option>
                ))}
              </select>
              <select aria-label={`${s.id} kind`} className={field} value={s.kind} onChange={(e) => patchSlot(i, { kind: e.target.value as ScheduleKind })}>
                {KINDS.map((k) => (
                  <option key={k} value={k}>{label(k)}</option>
                ))}
              </select>
              <input
                type="number"
                min={1}
                max={1440}
                aria-label={`${s.id} minutes`}
                className={`${field} w-20`}
                value={s.minutes}
                onChange={(e) => patchSlot(i, { minutes: Math.max(1, clamp(e.target.value)) })}
              />
              <button type="button" onClick={() => { setSlots(slots.filter((_, j) => j !== i)); setExtraIds(extraIds.filter((x) => x !== s.id)); }} aria-label={`Remove slot ${s.id}`}>
                Remove
              </button>
            </li>
          ))}
        </ul>
        <button type="button" className="mt-2 text-[12px]" onClick={addSlot} disabled={slots.length >= MAX_SLOTS}>
          Add slot
        </button>
      </fieldset>

      <fieldset className="mt-5">
        <legend className="text-[12px] mb-2">Compare on (higher is better)</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px]">
          {OBJECTIVES.map((o) => (
            <label key={o} className="flex items-center gap-1.5">
              <input type="checkbox" checked={objectives.includes(o)} onChange={() => toggle(objectives, setObjectives, o)} />
              {label(o)}
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset className="mt-5">
        <legend className="text-[12px] mb-2">One more hour (optional)</legend>
        <label className="text-[12px] flex items-center gap-2">
          Add 60 minutes to
          <select
            className={field}
            value={extraDay ?? ""}
            onChange={(e) => setExtraDay(e.target.value === "" ? null : Number(e.target.value))}
          >
            <option value="">no day</option>
            {DAYS.map((d, j) => (
              <option key={d} value={j}>{d}</option>
            ))}
          </select>
        </label>
        {extraDay !== null && (
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-[12px] mt-2">
            {slots.length === 0 && <span className="text-[var(--text-dim)]">Add slots to pick candidates.</span>}
            {slots.map((s) => (
              <label key={s.id} className="flex items-center gap-1.5">
                <input type="checkbox" checked={extraIds.includes(s.id)} onChange={() => toggle(extraIds, setExtraIds, s.id)} />
                {s.id} candidate
              </label>
            ))}
          </div>
        )}
      </fieldset>

      <div className="mt-5">
        <button type="button" onClick={submit} disabled={run.isPending}>
          {run.isPending ? "Computing…" : "Compare options"}
        </button>
      </div>

      <div className="mt-5" aria-live="polite">
        {run.isPending && <p className="text-[12px] text-[var(--text-dim)]">Computing options…</p>}
        {run.isError && (
          <div role="alert" className="text-[12px]">
            <p>Could not compute: {run.error.message}</p>
            <button type="button" className="mt-2" onClick={submit}>Retry</button>
          </div>
        )}
        {out && <Result out={out} />}
      </div>
    </div>
  );
}

function Result({ out }: { out: SchedulePreview }) {
  const d = out.data;
  const objs = d.objectives;
  return (
    <div className="space-y-3 text-[12px]">
      <p>
        {d.subsets_feasible} of {d.subsets_enumerated} combinations fit; {d.frontier.length} not beaten on the
        selected measures ({d.subsets_dominated} beaten). Status: {out.status}.
      </p>
      {out.reasons.map((r) => (
        <p key={r} className="text-[var(--text-dim)]">{r}</p>
      ))}
      {d.protocol_compatibility === "unknown" && (
        <p role="note">Protocol compatibility unknown: do not use this schedule as a suggestion.</p>
      )}
      {d.binding.length > 0 && (
        <ul aria-label="Binding days">
          {d.binding.map((b) => (
            <li key={b.slot_id}>
              Slot {b.slot_id} on {DAYS[b.day]} needs {b.minutes} min, {b.residual} left: short by {b.deficit}.
            </li>
          ))}
        </ul>
      )}
      {d.frontier.length === 0 && out.status !== "insufficient" && <p>No feasible option.</p>}
      {d.frontier.length > 0 && (
        <div className="overflow-x-auto">
          <table aria-label="Options not beaten on the selected measures" className="border-collapse">
            <thead>
              <tr>
                {objs.map((o) => (
                  <th key={o} scope="col" className="text-left font-normal pr-4 opacity-70">{label(o)}</th>
                ))}
                <th scope="col" className="text-left font-normal pr-4 opacity-70">Options (slot ids)</th>
              </tr>
            </thead>
            <tbody>
              {d.frontier.map((row) => (
                <tr key={row.text} title={row.text}>
                  {objs.map((o) => (
                    <td key={o} className="pr-4 py-0.5 tabular-nums">{row.objectives[o]}</td>
                  ))}
                  <td className="pr-4 py-0.5">
                    {row.options.map((o) => (o.slot_ids.length ? o.slot_ids.join("+") : "none")).join(" · ")}
                    {row.option_count > row.options.length && ` (+${row.option_count - row.options.length} more)`}
                    {row.options.some((o) => o.adjacent_court_lift_pairs > 0) && " · court next to lift on some"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d.one_more_hour && (
        <p>
          {d.one_more_hour.text}
          {d.one_more_hour.newly_feasible.length > 0 &&
            `: ${d.one_more_hour.newly_feasible.map((n) => n.slot_ids.join("+")).join(" · ")}`}
          .
        </p>
      )}
      <p className="text-[10.5px] text-[var(--text-dim)]">{d.claims}. Provisional; never sent to Hevy.</p>
    </div>
  );
}
