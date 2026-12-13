"use client";

import "./availability.css";
import { useState } from "react";
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";

// Types and fetch live here until wiring moves them into lib/api.ts (docs/audits/pc-availability-wiring.md).
interface Day {
  date: string; weekday: string; is_today: boolean; is_past: boolean; week_starts: boolean;
  gym_minutes: number | null; gym_state: string; court_minutes: number | null; court_state: string;
  court_priority: string | null; locked: boolean; locked_events: string[]; status: "unknown" | "confirmed" | "unavailable";
  version: number; updated_at: string | null;
}
interface Week { as_of: string; start: string; days: Day[]; schedule: unknown; schedule_status: string; note: string }
interface Draft { gym: string; court: string; prio: string; locked: boolean }

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const KEY = process.env.NEXT_PUBLIC_SHC_KEY ?? "";
const addDays = (iso: string, n: number) => {
  const d = new Date(`${iso}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};
const md = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

async function load(start: string | null): Promise<Week> {
  const res = await fetch(`${BASE}/api/training/availability${start ? `?start=${start}` : ""}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} /api/training/availability`);
  return res.json();
}

const fromDay = (d: Day): Draft => ({
  gym: d.gym_minutes == null ? "" : String(d.gym_minutes),
  court: d.court_minutes == null ? "" : String(d.court_minutes),
  prio: d.court_priority ?? "",
  locked: d.locked,
});
const num = (s: string): number | null => (s.trim() === "" ? null : Number(s));
const future = (d: Day) => !d.is_past && !d.is_today;
const describe = (d: Day) =>
  `${d.gym_minutes == null ? "gym unknown" : d.gym_minutes === 0 ? "gym unavailable" : `gym ${d.gym_minutes} min`}, ${
    d.court_minutes == null ? "court unknown" : d.court_minutes === 0 ? "no court" : `court ${d.court_minutes} min${d.court_priority ? ` (${d.court_priority})` : ""}`
  }`;

function changes(d: Day, x: Draft): Record<string, unknown> {
  const o: Record<string, unknown> = {};
  const base = fromDay(d);
  if (x.gym !== base.gym) o.gym_minutes = num(x.gym);
  if (x.court !== base.court) o.court_minutes = num(x.court);
  if (x.prio !== base.prio) o.court_priority = x.prio || null;
  if (x.locked !== base.locked) o.locked = x.locked;
  return o;
}

function Editor({ d, x, set, newer, id }: { d: Day; x: Draft; set: (p: Partial<Draft>) => void; newer?: Day; id: string }) {
  return (
    <div className="av-fields">
      <div className="av-f">
        <label htmlFor={`${id}-gym`}>Gym time (min)</label>
        <input id={`${id}-gym`} inputMode="numeric" type="number" min={0} max={300} placeholder="unknown" value={x.gym} onChange={(e) => set({ gym: e.target.value })} />
        <div className="av-quick">
          <button className="btn btn-ghost" type="button" onClick={() => set({ gym: "0" })}>Unavailable</button>
          <button className="btn btn-ghost" type="button" onClick={() => set({ gym: "" })}>Unknown</button>
        </div>
      </div>
      <div className="av-f">
        <label htmlFor={`${id}-court`}>Court commitment (min)</label>
        <input id={`${id}-court`} inputMode="numeric" type="number" min={0} max={480} placeholder="unknown" value={x.court} onChange={(e) => set({ court: e.target.value })} />
        <div className="av-quick">
          <button className="btn btn-ghost" type="button" onClick={() => set({ court: "0", prio: "" })}>No court</button>
          <button className="btn btn-ghost" type="button" onClick={() => set({ court: "", prio: "" })}>Unknown</button>
        </div>
      </div>
      <div className="av-f">
        <label htmlFor={`${id}-prio`}>Court priority</label>
        <select id={`${id}-prio`} value={x.prio} onChange={(e) => set({ prio: e.target.value })}>
          <option value="">Not set</option>
          <option value="fixed">Fixed</option>
          <option value="flexible">Flexible</option>
        </select>
        <div className="av-quick">
          <label style={{ display: "flex", gap: 8, alignItems: "center", minHeight: 44, textTransform: "none", letterSpacing: 0 }}>
            <input type="checkbox" style={{ minHeight: 0, width: 20, height: 20 }} checked={x.locked} onChange={(e) => set({ locked: e.target.checked })} />
            Lock this day
          </label>
        </div>
      </div>
      {d.locked_events.length > 0 && <p className="av-note">Locked events: {d.locked_events.join(", ")}.</p>}
      {newer && <p className="av-cmp" role="status">A newer saved entry exists: {describe(newer)}. Your edits are kept; save again to overwrite it.</p>}
    </div>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return <section className="tr-card av" id="schedule" aria-labelledby="av-h">{children}</section>;
}

export function Availability() {
  const qc = useQueryClient();
  const [offset, setOffset] = useState(0);
  const [sel, setSel] = useState(0);
  const [list, setList] = useState(false);
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [newer, setNewer] = useState<Record<string, Day>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [navMsg, setNavMsg] = useState<string | null>(null);
  const [start, setStart] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["availability", start], queryFn: () => load(start), placeholderData: keepPreviousData });
  const w = q.data;
  if (q.error && !w) {
    return (
      <Shell>
        <p className="tr-err" role="alert">Couldn&apos;t load availability: {String(q.error)} <button className="btn btn-ghost" onClick={() => q.refetch()}>Retry</button></p>
      </Shell>
    );
  }
  if (!w) return null;
  const draft = (d: Day) => drafts[d.date] ?? fromDay(d);
  const dirty = w.days.filter((d) => Object.keys(changes(d, draft(d))).length > 0);
  const patch = (d: Day) => (p: Partial<Draft>) => {
    setMsg(null);
    setDrafts((s) => ({ ...s, [d.date]: { ...draft(d), ...p } }));
  };
  const move = (n: number) => {
    if (dirty.length > 0) {
      setNavMsg("Save or cancel your edits before changing week; unsaved days on another week would be lost.");
      return;
    }
    setNavMsg(null);
    const o = Math.max(0, offset + n);
    setOffset(o);
    setSel(0);
    setStart(o === 0 ? null : addDays(w.as_of, o * 7));
  };
  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const res = await fetch(`${BASE}/api/training/availability`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...(KEY ? { "X-SHC-Key": KEY } : {}) },
        body: JSON.stringify({ days: dirty.map((d) => ({ date: d.date, expected_version: d.version, ...changes(d, draft(d)) })) }),
      });
      if (res.status === 409) {
        const cur: Day[] = (await res.json()).detail?.current ?? [];
        setNewer(Object.fromEntries(cur.map((c) => [c.date, c])));
        qc.setQueryData<Week>(["availability", start], (o) => (o ? { ...o, days: o.days.map((d) => cur.find((c) => c.date === d.date) ?? d) } : o));
        setMsg("Someone saved a newer entry. Your edits are kept below; review and save again.");
        return;
      }
      if (!res.ok) {
        const e = await res.json().catch(() => ({}));
        setMsg(typeof e.detail === "string" ? e.detail : `Save failed (${res.status}).`);
        return;
      }
      setDrafts({});
      setNewer({});
      setMsg("Saved.");
      await qc.invalidateQueries({ queryKey: ["availability"] });
    } catch (e) {
      setMsg(`Save failed: ${String(e)}`);
    } finally {
      setBusy(false);
    }
  };
  const d0 = w.days[Math.min(sel, w.days.length - 1)];
  return (
    <Shell>
      <div className="av-head">
        <div>
          <span className="tr-label">Next seven days · optional</span>
          <h3 id="av-h">Schedule inputs</h3>
          <p>Tell the planner what each day allows. Empty means unknown, zero means unavailable. Nothing here is a promise or a plan.</p>
        </div>
        <div className="av-tools">
          <button className="btn btn-ghost" type="button" disabled={offset === 0} onClick={() => move(-1)} aria-label="Previous seven days">‹ Earlier</button>
          <button className="btn btn-ghost" type="button" onClick={() => move(1)} aria-label="Next seven days">Later ›</button>
          <button className="btn btn-ghost" type="button" aria-pressed={list} onClick={() => setList((v) => !v)}>{list ? "Week view" : "List view"}</button>
        </div>
      </div>

      {navMsg && dirty.length > 0 && <p className="av-note" role="status">{navMsg}</p>}
      {!list && (
        <>
          <div className="av-row" role="group" aria-label="Pick a day">
            {w.days.map((d, i) => (
              <button key={d.date} type="button" className={`av-day${d.week_starts ? " monday" : ""}`} aria-pressed={i === sel} onClick={() => setSel(i)} aria-label={`${d.weekday} ${md(d.date)}, ${d.status}, ${describe(d)}${d.week_starts ? ", new week budget starts" : ""}${d.locked ? ", locked" : ""}${dirty.some((x) => x.date === d.date) ? ", unsaved edits" : ""}`}>
                <span className="av-wd">{d.weekday.slice(0, 3)}</span>
                <span className="av-dn">{md(d.date).split(" ")[1]}</span>
                <span className="av-st"><span className="av-long">{d.status}</span><span className="av-short" aria-hidden="true">{d.status === "unknown" ? "?" : d.status === "confirmed" ? "set" : "off"}</span></span>
                {d.is_today && <span className="av-tag">Today</span>}
                {d.week_starts && <span className="av-tag" style={{ color: "var(--text-muted)" }}><span className="av-long">Week starts</span><span className="av-short" aria-hidden="true">wk</span></span>}
                {d.locked && <span className="av-tag" style={{ color: "var(--text-muted)" }}><span className="av-long">Locked</span><span className="av-short" aria-hidden="true">lk</span></span>}
                {dirty.some((x) => x.date === d.date) && <span className="av-dirty"><span className="av-long">edited</span><span className="av-short" aria-hidden="true">•</span></span>}
                <span className="av-sum">{describe(d)}</span>
              </button>
            ))}
          </div>
          <div className="av-ed">
            <h4>{d0.weekday} {md(d0.date)}{d0.is_today ? " · today" : ""} · {d0.status}{future(d0) ? " · provisional, nothing is sent" : ""}</h4>
            <Editor d={d0} x={draft(d0)} set={patch(d0)} newer={newer[d0.date]} id="av-sel" />
          </div>
        </>
      )}
      {list && (
        <div className="av-list">
          {w.days.map((d) => (
            <div key={d.date} className="av-list-day">
              <h4 style={{ margin: 0, font: "600 18px var(--font-display)" }}>{d.weekday} {md(d.date)}{d.is_today ? " · today" : ""}{d.week_starts ? " · week starts" : ""} · {d.status}{future(d) ? " · provisional, nothing is sent" : ""}</h4>
              <Editor d={d} x={draft(d)} set={patch(d)} newer={newer[d.date]} id={`av-${d.date}`} />
            </div>
          ))}
        </div>
      )}

      <div className="av-act">
        <button className="btn btn-primary" type="button" disabled={busy || dirty.length === 0} onClick={save}>{busy ? "Saving…" : `Save${dirty.length ? ` ${dirty.length} day${dirty.length > 1 ? "s" : ""}` : ""}`}</button>
        <button className="btn btn-ghost" type="button" disabled={busy || (dirty.length === 0 && Object.keys(newer).length === 0)} onClick={() => { setDrafts({}); setNewer({}); setMsg(null); }}>Cancel</button>
        <span className="av-note" role="status">{msg}</span>
      </div>

      <div className="av-slot">
        <b>Schedule · not built yet</b>
        <p>The proposed week and the preview of changed sessions will appear here once the engine decides it. Days above stay provisional until then, and a future day cannot send.</p>
      </div>
    </Shell>
  );
}
