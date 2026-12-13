"use client";

import "./execution-history.css";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { SEGMENTS, countsText, flagText, movementLabel, sentence, stateLabel, widest, widths, type XhReport } from "@/lib/execution-history";

// Fetch lives here until wiring moves it into lib/api.ts (docs/audits/pc-execution-history-wiring.md).
const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const md = (iso: string) => new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
const LABEL = { performed: "Performed", substituted: "Substituted", omitted: "Not done", unknown: "Unknown" } as const;

async function load(): Promise<XhReport> {
  const res = await fetch(`${BASE}/api/training/execution-history?weeks=8`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} /api/training/execution-history`);
  return res.json();
}

function Wrap({ children }: { children: React.ReactNode }) {
  return <div className="xh" id="execution-history">{children}</div>;
}

export function ExecutionHistory() {
  const q = useQuery({ queryKey: ["execution-history"], queryFn: load, staleTime: 5 * 60_000 });
  if (q.error && !q.data) {
    return (
      <Wrap>
        <p className="ts-error" role="alert">Couldn&apos;t load plan history: {String(q.error)} <button className="btn btn-ghost" type="button" onClick={() => q.refetch()}>Retry</button></p>
      </Wrap>
    );
  }
  if (!q.data) return <Wrap><div className="ts-skeleton" role="status" aria-label="Loading plan history" style={{ height: 120 }} /></Wrap>;
  const r = q.data;
  const max = widest(r.data.positions);
  const out = r.counts.excluded_by_reason.not_delivered ?? 0;
  return (
    <Wrap>
      <p className="xh-sentence">{sentence(r)}</p>
      <ul className="xh-legend" aria-label="Legend">
        {SEGMENTS.map((k) => (
          <li key={k}>
            <span className="xh-key xh-seg" style={k === "unknown" ? { border: "1px dashed var(--text-muted)" } : { background: `var(--series-${k === "performed" ? 1 : k === "omitted" ? 2 : 3})` }} aria-hidden="true" />
            {LABEL[k]}
          </li>
        ))}
      </ul>
      {r.data.positions.length === 0 && r.reasons.map((x) => <p key={x} className="xh-flag">{x}</p>)}
      <ul className="xh-rows">
        {r.data.positions.map((p) => {
          const w = widths(p, max);
          const flag = flagText(p);
          return (
            <li key={p.position} className="xh-row">
              <div className="xh-head">
                <span className="xh-pos">Position {p.position}</span>
                <h4 className="xh-name">{movementLabel(p.movement)}{p.movements.length > 1 ? ` and ${p.movements.length - 1} more` : ""}</h4>
              </div>
              <div className="xh-bar" role="img" aria-label={countsText(p)}>
                {SEGMENTS.map((k) => (w[k] > 0 ? <div key={k} className={`xh-seg ${k}`} style={{ width: `${w[k]}%` }} /> : null))}
              </div>
              <p className="xh-counts">{countsText(p)}</p>
              {flag && (
                <p className="xh-flag">
                  {flag}{" "}
                  {p.question_id && <Link href="/lab#coach-questions">See the coach question</Link>}
                </p>
              )}
              <details>
                <summary>Dates ({p.dates.length})</summary>
                <ul className="xh-dates">
                  {p.dates.map((d) => (
                    <li key={`${d.date}-${d.revision}`}>
                      <span>{md(d.date)}</span><span>{stateLabel(d.state)}</span><span>{movementLabel(d.movement)}</span>
                    </li>
                  ))}
                </ul>
              </details>
            </li>
          );
        })}
      </ul>
      <p className="xh-counts">
        {r.data.from} to {r.data.to} · {r.counts.eligible} known outcomes
        {out > 0 ? ` · ${out} plan${out === 1 ? "" : "s"} never reached Hevy and ${out === 1 ? "is" : "are"} left out` : ""}
        {r.data.unplanned_movements > 0 ? ` · ${r.data.unplanned_movements} unplanned movement${r.data.unplanned_movements === 1 ? "" : "s"} not shown` : ""}
      </p>
      <details className="xh-method">
        <summary>How this is built</summary>
        <p>{r.data.method}</p>
      </details>
    </Wrap>
  );
}
