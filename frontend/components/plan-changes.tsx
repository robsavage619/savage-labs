"use client";

import "./plan-changes.css";
import { useQuery } from "@tanstack/react-query";
import { planChangeRows, summary, type AvailabilityDay, type Preview } from "@/lib/plan-changes";

// Fetches live here until wiring moves them into lib/api.ts (docs/audits/wpc-plan-changes-wiring.md).
const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

async function get<T>(path: string): Promise<T> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} ${path}`);
  return res.json();
}

const md = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

function Wrap({ children }: { children: React.ReactNode }) {
  return <div className="wpc" id="proposed-changes">{children}</div>;
}

export function PlanChanges() {
  const prev = useQuery({ queryKey: ["plan-preview"], queryFn: () => get<Preview>("/api/training/preview"), staleTime: 60_000 });
  const avail = useQuery({ queryKey: ["availability", null], queryFn: () => get<{ days: AvailabilityDay[] }>("/api/training/availability") });
  const err = prev.error ?? avail.error;
  if (err && !(prev.data && avail.data)) {
    return (
      <Wrap>
        <p className="ts-error" role="alert">
          Couldn&apos;t load the proposal: {String(err)}{" "}
          <button className="btn btn-ghost" type="button" onClick={() => { prev.refetch(); avail.refetch(); }}>Retry</button>
        </p>
      </Wrap>
    );
  }
  if (!prev.data || !avail.data) {
    return <Wrap><div className="ts-skeleton" role="status" aria-label="Loading the proposal" style={{ height: 120 }} /></Wrap>;
  }
  const days = avail.data.days;
  const rows = planChangeRows(prev.data, days);
  const changed = new Set(rows.map((r) => r.date));
  return (
    <Wrap>
      <p className="wpc-lede">
        <span className="wpc-tag">Proposal · not saved</span> {summary(prev.data)} Only days that differ from the accepted plan are listed.
      </p>
      <ol className="wpc-strip" aria-label="The next seven days; changed days are outlined">
        {days.map((d) => (
          <li key={d.date} className={`wpc-cell${changed.has(d.date) ? " is-changed" : ""}`}>
            <span className="wpc-wd">{d.weekday.slice(0, 3)}</span>
            <span className="wpc-dn">{md(d.date).split(" ")[1]}</span>
            <span className="wpc-mark">{changed.has(d.date) ? "diff" : "same"}</span>
          </li>
        ))}
      </ol>
      {rows.length > 0 && (
        <ul className="wpc-rows">
          {rows.map((r) => {
            const mins = parseInt(r.window, 10);
            const cap = /of (\d+) available/.exec(r.window);
            const pct = Math.min(100, Math.round((mins / (cap ? Number(cap[1]) : mins || 1)) * 100));
            return (
              <li key={r.date} className="wpc-row">
                <div className="wpc-head">
                  <h4 className="wpc-day">{r.weekday} {md(r.date)}</h4>
                  <span className="wpc-tag">{r.label}</span>
                </div>
                <div className="wpc-cmp">
                  <div className="wpc-side"><b>Current</b><span className={r.hasCurrent ? undefined : "wpc-none"}>{r.current}</span></div>
                  <div className="wpc-side is-proposed"><b>Proposed</b>{r.proposed}</div>
                </div>
                <div className="wpc-win">
                  <span className="wpc-win-t">Window: {r.window}</span>
                  <div className="wpc-track" role="img" aria-label={`${mins} minutes of the available window`}><div className="wpc-fill" style={{ width: `${pct}%` }} /></div>
                </div>
                {r.why.length > 0 && (<><p className="wpc-sub">Why</p><ul className="wpc-why">{r.why.map((w) => <li key={w}>{w}</li>)}</ul></>)}
                {r.uncertainty.length > 0 && (<><p className="wpc-sub">What is uncertain</p><ul className="wpc-unc">{r.uncertainty.map((w) => <li key={w}>{w}</li>)}</ul></>)}
              </li>
            );
          })}
        </ul>
      )}
      <details className="wpc-method">
        <summary>How this is built</summary>
        <p>The server compares the schedule with the plans already accepted. A day is listed when it has no accepted plan or its accepted session differs. No exercises are proposed, and nothing is written.</p>
        <p>Minutes are the window the schedule would use. The bar shows that window against the gym time you entered, when there is one.</p>
      </details>
    </Wrap>
  );
}
