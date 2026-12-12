"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

// Types and fetch live here until wiring moves them into lib/api.ts (see docs/audits/p10-wiring.md).
type Item = { evidence: string; as_of: string; slug?: string; metric?: string; target?: string; marker?: string; label?: string; status?: string; contradictory?: boolean };
type Section = { id: string; items: Item[]; empty: boolean; note: string | null; [k: string]: unknown };
export interface JournalReport {
  as_of: string;
  status: string;
  reasons: string[];
  data: {
    year: number;
    quarter: number;
    cutoff: string;
    open: boolean;
    label: string;
    revision: number | null;
    header: string;
    correction?: string;
    changed_sections?: string[];
    missing_sections: string[];
    sections: Record<string, Section>;
    edition_label: string;
    text: string;
  };
}

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
async function load(year: number, quarter: number, revision: number | null): Promise<JournalReport> {
  const qs = `year=${year}&quarter=${quarter}${revision ? `&revision=${revision}` : ""}`;
  const res = await fetch(`${BASE}/api/research/journal?${qs}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} /api/research/journal`);
  return res.json();
}

const TITLES: [string, string][] = [
  ["summary", "Opening summary"],
  ["longitudinal", "Longitudinal comparisons"],
  ["original", "Original results"],
  ["null", "Failed and null findings"],
  ["replications", "Replications"],
  ["calibration", "Forecast calibration"],
  ["healthspan", "Healthspan observations"],
  ["unresolved", "Unresolved questions"],
  ["methodology", "Methodology"],
];

// The header repeats on every printed page and names the edition only.
const PRINT_CSS = `
@media print {
  body * { visibility: hidden; }
  .journal-print, .journal-print * { visibility: visible; }
  .journal-print { position: absolute; left: 0; top: 0; width: 100%; }
  .journal-head { position: fixed; top: 0; left: 0; right: 0; font-size: 10px; border-bottom: 1px solid #999; }
  .journal-body { padding-top: 24px; }
  .journal-section { break-inside: avoid; page-break-inside: avoid; }
  .journal-section h3 { break-after: avoid; page-break-after: avoid; }
  .journal-noprint { display: none !important; }
  @page { margin: 16mm; }
}`;

function currentQuarter(): { year: number; quarter: number } {
  const d = new Date();
  return { year: d.getFullYear(), quarter: Math.floor(d.getMonth() / 3) + 1 };
}

export function LabJournal() {
  const now = currentQuarter();
  const [year, setYear] = useState(now.quarter === 1 ? now.year - 1 : now.year);
  const [quarter, setQuarter] = useState(now.quarter === 1 ? 4 : now.quarter - 1);
  const [revision, setRevision] = useState<number | null>(null);
  const q = useQuery({ queryKey: ["research-journal", year, quarter, revision], queryFn: () => load(year, quarter, revision), staleTime: 5 * 60 * 1000 });
  return (
    <div className="ts-card" style={{ display: "grid", gap: 12 }}>
      <style>{PRINT_CSS}</style>
      <div className="journal-noprint" style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
        <label>
          Year <input type="number" min={2020} max={2100} value={year} onChange={(e) => { setYear(Number(e.target.value)); setRevision(null); }} style={{ width: 80 }} />
        </label>
        <label>
          Quarter{" "}
          <select value={quarter} onChange={(e) => { setQuarter(Number(e.target.value)); setRevision(null); }}>
            {[1, 2, 3, 4].map((n) => (
              <option key={n} value={n}>
                Q{n}
              </option>
            ))}
          </select>
        </label>
        <label>
          Revision{" "}
          <input type="number" min={1} value={revision ?? ""} placeholder="latest" onChange={(e) => setRevision(e.target.value ? Number(e.target.value) : null)} style={{ width: 80 }} />
        </label>
        <button type="button" onClick={() => window.print()} disabled={!q.data}>
          Print or save as PDF
        </button>
      </div>
      {q.error ? (
        <p className="ts-error" role="alert">
          Couldn&apos;t load: {String(q.error)}{" "}
          <button type="button" onClick={() => q.refetch()}>
            Retry
          </button>
        </p>
      ) : !q.data ? (
        <div className="ts-skeleton" role="status" aria-label="Loading journal" style={{ height: 160 }} />
      ) : (
        <article className="journal-print">
          <div className="journal-head">{q.data.data.header}</div>
          <div className="journal-body" style={{ display: "grid", gap: 12 }}>
            <p style={{ margin: 0 }}>
              {q.data.data.edition_label}. {q.data.data.label}
            </p>
            {q.data.data.correction && <p style={{ margin: 0 }}>{q.data.data.correction}</p>}
            {q.data.reasons.map((r) => (
              <p key={r} style={{ margin: 0 }}>
                {r}
              </p>
            ))}
            {TITLES.map(([id, title]) => {
              const s = q.data!.data.sections[id];
              return (
                <section key={id} className="journal-section" aria-labelledby={`j-${id}`}>
                  <h3 id={`j-${id}`} style={{ margin: "0 0 4px", fontSize: 14 }}>
                    {title}
                    {q.data!.data.changed_sections?.includes(id) ? " (changed in this revision)" : ""}
                  </h3>
                  {s.note && <p style={{ margin: 0 }}>{s.note}</p>}
                  {s.empty && id !== "summary" && <p style={{ margin: 0 }}>No evidence recorded for this section.</p>}
                  {s.items.length > 0 && (
                    <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
                      {s.items.map((i) => (
                        <li key={i.evidence}>
                          {i.slug ?? i.metric ?? i.target ?? i.marker}: {i.label ?? i.status}
                          {i.contradictory ? " [contradictory evidence]" : ""} ({i.evidence}, as of {i.as_of})
                        </li>
                      ))}
                    </ul>
                  )}
                </section>
              );
            })}
          </div>
        </article>
      )}
    </div>
  );
}
