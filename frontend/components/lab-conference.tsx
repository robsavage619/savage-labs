"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

// Types and fetch live here until wiring moves them into lib/api.ts (see docs/audits/p9-wiring.md).
type Statement = {
  id: string;
  kind: string;
  lens: string;
  date: string;
  author: string | null;
  text: string;
  source: { type: string; id: string };
};
export interface ConferenceReport {
  as_of: string;
  status: string;
  reasons: string[];
  counts: { eligible: number; excluded_by_reason: Record<string, number> };
  data: {
    week_start: string;
    week_end: string;
    statements: Statement[];
    lenses: Record<string, string[]>;
    specialists: Record<string, { name: string; statements: string[] }>;
    heartbeats: { count: number; note: string };
    unavailable: Record<string, string>;
    no_work_recorded: boolean;
    correction?: string;
    blockers: { basis: string; awaiting_review: { id: string; slug: string; since: string }[]; roadmap_needs: { id: string; needs: string }[] };
    edition: { label: string; revision: number | null };
  };
}

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
async function load(week: string | null): Promise<ConferenceReport> {
  const res = await fetch(`${BASE}/api/research/conference${week ? `?week=${week}` : ""}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} /api/research/conference`);
  return res.json();
}

const LENSES = ["discovery", "methods", "replication", "simulation", "director"] as const;
const th = { textAlign: "left", fontWeight: 500, padding: "4px 12px 4px 0", opacity: 0.7 } as const;
const td = { padding: "4px 12px 4px 0", verticalAlign: "top" } as const;

/** Last eight complete Monday-start weeks, newest first, from the report's own as_of date. */
function weekChoices(asOf: string): string[] {
  const d = new Date(`${asOf}T12:00:00Z`);
  d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7) - 7);
  return Array.from({ length: 8 }, (_, i) => {
    const w = new Date(d);
    w.setUTCDate(w.getUTCDate() - 7 * i);
    return w.toISOString().slice(0, 10);
  });
}

export function LabConference() {
  const [week, setWeek] = useState<string | null>(null);
  const [lens, setLens] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["research-conference", week], queryFn: () => load(week), staleTime: 5 * 60 * 1000 });
  if (q.error)
    return (
      <p className="ts-error" role="alert">
        Couldn&apos;t load: {String(q.error)}{" "}
        <button type="button" onClick={() => q.refetch()}>
          Retry
        </button>
      </p>
    );
  if (!q.data) return <div className="ts-skeleton" role="status" aria-label="Loading weekly conference" style={{ height: 160 }} />;
  const d = q.data.data;
  const shown = d.statements.filter((s) => !lens || s.lens === lens);
  return (
    <div className="ts-card" style={{ display: "grid", gap: 12 }}>
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
        <label>
          Week of{" "}
          <select value={d.week_start} onChange={(e) => setWeek(e.target.value)}>
            {weekChoices(q.data.as_of).map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
        </label>
        <div role="group" aria-label="Filter by lens" style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <button type="button" aria-pressed={lens === null} onClick={() => setLens(null)}>
            All
          </button>
          {LENSES.map((l) => (
            <button key={l} type="button" aria-pressed={lens === l} onClick={() => setLens(l)}>
              {l} ({d.lenses[l]?.length ?? 0})
            </button>
          ))}
        </div>
      </div>
      <p style={{ margin: 0 }}>
        {d.week_start} to {d.week_end}. {d.edition.label}
        {d.edition.revision ? `, revision ${d.edition.revision}` : ""}. {q.data.counts.eligible} recorded item(s); {d.heartbeats.count} job heartbeat(s) are not counted as work.
      </p>
      {d.correction && <p style={{ margin: 0 }}>{d.correction}</p>}
      {q.data.reasons.map((r) => (
        <p key={r} style={{ margin: 0 }}>
          {r}
        </p>
      ))}
      {shown.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table aria-label="Recorded work this week" style={{ borderCollapse: "collapse", fontSize: 13, minWidth: 360 }}>
            <thead>
              <tr>
                {["Date", "Lens", "Who", "What", "Source"].map((h) => (
                  <th key={h} scope="col" style={th}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {shown.map((s) => (
                <tr key={s.id}>
                  <th scope="row" style={{ ...td, fontWeight: 400, textAlign: "left" }}>
                    {s.date}
                  </th>
                  <td style={td}>{s.lens}</td>
                  <td style={td}>{s.author ? (d.specialists[s.author]?.name ?? s.author) : "system"}</td>
                  <td style={td}>{s.text}</td>
                  <td style={td}>
                    {s.source.type} {s.source.id}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p style={{ margin: 0, fontSize: 13 }}>
        Unavailable: {Object.values(d.unavailable).join("; ")}.
      </p>
      <p style={{ margin: 0, fontSize: 13 }}>
        Blockers ({d.blockers.basis}): {d.blockers.awaiting_review.length} awaiting review, {d.blockers.roadmap_needs.length} roadmap question(s) waiting on something.
      </p>
    </div>
  );
}
