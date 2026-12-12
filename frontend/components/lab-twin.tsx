"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api, type TwinPreview, type TwinSlot, type TwinArm } from "@/lib/api";
import { Eyebrow } from "@/components/ui/metric";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const KINDS: TwinSlot["kind"][] = ["lift", "court", "cardio", "sleep_opportunity", "mobility"];
const field = "bg-transparent border border-[var(--hairline)] rounded px-2 py-1 text-[12px] tabular-nums";
const TH = "text-left font-normal pr-3 opacity-70";
const TD = "pr-3 py-0.5 align-top";
const TR = "text-left font-normal pr-3";

/** Most recent Pacific Monday on or before today. */
function thisMonday(): string {
  const d = new Date(new Date().toLocaleString("en-US", { timeZone: "America/Los_Angeles" }));
  d.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function Totals({ arms }: { arms: TwinArm[] }) {
  const rows: [string, (a: TwinArm) => number | null][] = [
    ["Committed minutes", (a) => a.totals?.committed_minutes ?? null],
    ["Selected minutes", (a) => a.totals?.selected_minutes ?? null],
    ["Free minutes", (a) => a.totals?.free_minutes ?? null],
    ["Sessions", (a) => a.totals?.sessions ?? null],
    ["Lifting days", (a) => a.totals?.lift_days ?? null],
    ["Court minutes", (a) => a.totals?.court_minutes ?? null],
    ["Adjacent court/lift pairs", (a) => a.totals?.adjacent_court_lift_pairs ?? null],
  ];
  return (
    <div className="overflow-x-auto">
      <table aria-label="Scenario totals over the horizon" className="text-[12px] border-collapse">
        <thead>
          <tr>
            <th scope="col" className={TH}>
              Total over the horizon
            </th>
            {arms.map((a) => (
              <th key={a.label} scope="col" className={TH}>
                {a.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(([name, f]) => (
            <tr key={name}>
              <th scope="row" className={TR}>
                {name}
              </th>
              {arms.map((a, i) => {
                const v = f(a);
                const base = f(arms[0]);
                const d = i > 0 && v !== null && base !== null ? v - base : null;
                return (
                  <td key={a.label} className={TD}>
                    {v === null ? "unavailable" : v}
                    {d !== null && ` (${d > 0 ? "+" : ""}${d} vs baseline)`}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Analogues({ arm }: { arm: TwinArm }) {
  return (
    <div className="text-[12px]">
      <strong>{arm.label}</strong>
      {arm.analogues.length === 0 && <div>No history available.</div>}
      {arm.analogues.map((a) => (
        <div key={a.lift_days} className="mt-1">
          {a.lift_days} lifting day{a.lift_days === 1 ? "" : "s"}: {a.weeks} comparable past week{a.weeks === 1 ? "" : "s"}
          {a.date_range ? ` (${a.date_range[0]} to ${a.date_range[1]})` : ""}.
          {a.reason ? ` ${a.reason}.` : ""}
          <ul className="list-disc pl-5 my-0.5">
            {Object.values(a.outcomes).map((o) => (
              <li key={o.label}>
                {o.label}: {o.summary ? `median ${o.summary.median}, middle half ${o.summary.q1} to ${o.summary.q3} over ${o.weeks} weeks (${o.summary.note})` : (o.reason ?? "no estimate")}
              </li>
            ))}
          </ul>
          <div className="text-[var(--text-dim)]">Not matched: {a.not_matched.join("; ")}.</div>
        </div>
      ))}
      <div className="text-[var(--text-dim)]">Readiness for any future day: {arm.readiness.status}. {arm.readiness.note}.</div>
    </div>
  );
}

/** Content only: the kit Panel around it supplies the card header. */
export function LabTwin() {
  const [horizon, setHorizon] = useState(12);
  const [avail, setAvail] = useState<number[]>(Array(7).fill(120));
  const [locked, setLocked] = useState<number[]>(Array(7).fill(60));
  const [slots, setSlots] = useState<TwinSlot[]>([]);
  const [baseSel, setBaseSel] = useState<string[]>([]);
  const [altSel, setAltSel] = useState<string[]>([]);
  const [draft, setDraft] = useState<TwinSlot>({ id: "", day: 0, kind: "lift", minutes: 60 });
  const run = useMutation({
    mutationFn: () => {
      const week = (sel: string[]) => ({ available_minutes: avail, locked_minutes: locked, optional_slots: slots, selected_slot_ids: sel });
      return api.twinPreview({
        week_start: thisMonday(),
        horizon_weeks: horizon,
        baseline: { label: "Baseline", week: week(baseSel) },
        alternatives: [{ label: "Alternative", week: week(altSel) }],
      });
    },
  });
  const toggle = (set: string[], id: string) => (set.includes(id) ? set.filter((x) => x !== id) : [...set, id]);
  const setAt = (arr: number[], i: number, v: string) => arr.map((x, j) => (j === i ? Math.max(0, Math.min(1440, Number(v) || 0)) : x));
  const r: TwinPreview | undefined = run.data;
  const arms = r ? [r.data.baseline, ...r.data.alternatives] : [];

  return (
    <div className="shc-card shc-enter p-6 space-y-4">
      <Eyebrow>Scenarios · Digital twin</Eyebrow>
      <p className="text-[10.5px] text-[var(--text-dim)] -mt-3">
        Compare two repeated weekly schedules by time only. Nothing is predicted: no muscle gain, injury, recovery or sleep outcome. Future sessions stay provisional and are never sent to Hevy.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run.mutate();
        }}
        className="space-y-4"
      >
        <label className="grid gap-1 text-[12px]">
          Weeks (1 to 12)
          <input className={field} type="number" min={1} max={12} value={horizon} onChange={(e) => setHorizon(Math.max(1, Math.min(12, Number(e.target.value) || 1)))} />
        </label>
        <div className="overflow-x-auto">
          <table aria-label="Weekly budget in minutes" className="text-[12px] border-collapse">
            <thead>
              <tr>
                <th scope="col" className={TH} />
                {DAYS.map((d) => (
                  <th key={d} scope="col" className={TH}>
                    {d}
                  </th>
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
                  <th scope="row" className={TR}>
                    {name}
                  </th>
                  {arr.map((v, i) => (
                    <td key={i} className={TD}>
                      <input type="number" min={0} max={1440} value={v} aria-label={`${name} minutes ${DAYS[i]}`} className={`${field} w-16`} onChange={(e) => set(setAt(arr, i, e.target.value))} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <fieldset>
          <legend className="text-[12px] mb-2">Optional slots</legend>
          <div className="flex flex-wrap items-end gap-2 text-[12px]">
            <label className="grid gap-1 text-[12px]">
              Name
              <input className={field} type="text" value={draft.id} maxLength={40} onChange={(e) => setDraft({ ...draft, id: e.target.value })} />
            </label>
            <label className="grid gap-1 text-[12px]">
              Day
              <select className={field} value={draft.day} onChange={(e) => setDraft({ ...draft, day: Number(e.target.value) })}>
                {DAYS.map((d, i) => (
                  <option key={d} value={i}>
                    {d}
                  </option>
                ))}
              </select>
            </label>
            <label className="grid gap-1 text-[12px]">
              Kind
              <select className={field} value={draft.kind} onChange={(e) => setDraft({ ...draft, kind: e.target.value as TwinSlot["kind"] })}>
                {KINDS.map((k) => (
                  <option key={k} value={k}>
                    {k.replace("_", " ")}
                  </option>
                ))}
              </select>
            </label>
            <label className="grid gap-1 text-[12px]">
              Minutes
              <input className={field} type="number" min={1} max={1440} value={draft.minutes} onChange={(e) => setDraft({ ...draft, minutes: Math.max(1, Number(e.target.value) || 1) })} />
            </label>
            <button
              type="button"
              disabled={!draft.id.trim() || slots.length >= 12 || slots.some((s) => s.id === draft.id.trim())}
              onClick={() => {
                setSlots([...slots, { ...draft, id: draft.id.trim() }]);
                setDraft({ ...draft, id: "" });
              }}
            >
              Add slot
            </button>
          </div>
          {slots.length > 0 && (
            <table aria-label="Slots in each schedule" className="text-[12px] border-collapse mt-2">
              <thead>
                <tr>
                  {["Slot", "Baseline", "Alternative"].map((h) => (
                    <th key={h} scope="col" className={TH}>
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {slots.map((s) => (
                  <tr key={s.id}>
                    <th scope="row" className={TR}>
                      {s.id}: {DAYS[s.day]} {s.kind.replace("_", " ")} {s.minutes} min
                    </th>
                    <td className={TD}>
                      <input type="checkbox" aria-label={`${s.id} in baseline`} checked={baseSel.includes(s.id)} onChange={() => setBaseSel(toggle(baseSel, s.id))} />
                    </td>
                    <td className={TD}>
                      <input type="checkbox" aria-label={`${s.id} in alternative`} checked={altSel.includes(s.id)} onChange={() => setAltSel(toggle(altSel, s.id))} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </fieldset>
        <button type="submit" disabled={run.isPending}>
          Compare schedules
        </button>
      </form>
      {run.error && (
        <p className="ts-error" role="alert">
          {String(run.error)}{" "}
          <button type="button" onClick={() => run.mutate()}>
            Retry
          </button>
        </p>
      )}
      {r && (
        <>
          <p className="text-[12px]">Status: {r.status}.</p>
          {r.reasons.length > 0 && (
            <ul className="text-[12px] list-disc pl-5">
              {r.reasons.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          )}
          {arms.some((a) => a.shortfall_per_week.length > 0) && (
            <p className="text-[12px]" role="status">
              Shortfall per week: {arms.flatMap((a) => a.shortfall_per_week.map((s) => `${a.label} needs ${s} more minutes`)).join("; ")}. Nothing was cut to make it fit.
            </p>
          )}
          <Totals arms={arms} />
          <section aria-label="Past weeks like this one">
            <h4 className="text-[12px] mb-1">Descriptive history (not a forecast)</h4>
            {arms.map((a) => (
              <Analogues key={a.label} arm={a} />
            ))}
          </section>
          <section aria-label="Forecast gate">
            <h4 className="text-[12px] mb-1">Forecasts: {r.data.tier_c.status}</h4>
            <ul className="text-[12px] list-disc pl-5">
              {r.data.tier_c.reasons.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
            <details className="text-[12px]">
              <summary>What would unlock it</summary>
              <ul className="text-[12px] list-disc pl-5 my-1">
                {r.data.tier_c.missing_requirements.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </details>
          </section>
          <details className="text-[12px]">
            <summary>Assumptions</summary>
            <ul className="text-[12px] list-disc pl-5 my-1">
              {r.data.assumptions.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          </details>
        </>
      )}
    </div>
  );
}
