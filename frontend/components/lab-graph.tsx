"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { api, type GraphEdge } from "@/lib/api";
import { useWidth } from "@/components/kit";
import { Eyebrow } from "@/components/ui/metric";

const DOMAINS = ["all", "muscle", "body", "cardio", "recovery", "other"];
const th = "text-left font-normal pr-4 opacity-70";
const td = "pr-4 py-0.5";
type SortKey = "exposure" | "evidence_type" | "status" | "effect" | "independent_n";
// Status colors a result; line style (not color) shows the evidence type.
const STATUS_COLOR: Record<string, string> = {
  supported: "var(--positive)",
  contradicted: "var(--negative)",
  inconclusive: "var(--neutral)",
  pending: "var(--text-muted)",
  withdrawn: "var(--text-muted)",
};
const DASH: Record<string, string | undefined> = {
  randomized: undefined,
  fixed_block: "8 3",
  observational: "2 3",
  external_prior: "1 5",
};

const fmt = (v: number | null | undefined) => (v === null || v === undefined ? "n/a" : String(Math.round(v * 100) / 100));
const name = (id: string) => id.replace(/^intervention:/, "").replace(/_/g, " ");

export function LabGraph() {
  const [domain, setDomain] = useState("all");
  const [withdrawn, setWithdrawn] = useState(false);
  const [outcome, setOutcome] = useState<string | null>(null);
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "exposure", dir: 1 });
  const [picked, setPicked] = useState<string | null>(null);

  const all = useQuery({ queryKey: ["graph", domain, withdrawn], queryFn: () => api.graph(domain, withdrawn) });
  const outcomes = all.data?.data.outcomes ?? [];
  const current = outcome && outcomes.some((o) => o.id === outcome) ? outcome : (outcomes[0]?.id ?? null);

  const edges = useMemo(() => {
    const rows = (all.data?.data.edges ?? []).filter((e) => e.outcome === current);
    const val = (e: GraphEdge) => (sort.key === "exposure" ? name(e.exposure) : (e[sort.key] ?? ""));
    return [...rows].sort((a, b) => (val(a) < val(b) ? -sort.dir : val(a) > val(b) ? sort.dir : 0));
  }, [all.data, current, sort]);
  const sel = edges.find((e) => e.key === picked) ?? null;

  const head = (key: SortKey, label: string) => (
    <th scope="col" className={th} aria-sort={sort.key === key ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button type="button" onClick={() => setSort({ key, dir: sort.key === key && sort.dir === 1 ? -1 : 1 })}>
        {label}
      </button>
    </th>
  );

  return (
    <div className="shc-card shc-enter p-6">
      <Eyebrow>Evidence · reviewed findings only</Eyebrow>
      <p className="text-[10.5px] text-[var(--text-dim)] mt-0.5">
        Each row is a studied exposure and outcome, not a causal path. Evidence type and result status are separate.
        Effects from different links are never combined.
      </p>

      <div className="mt-3 flex flex-wrap items-center gap-4 text-[12px]">
        <label className="flex items-center gap-2">
          Domain
          <select value={domain} onChange={(e) => setDomain(e.target.value)} className="bg-transparent border border-[var(--hairline)] rounded px-2 py-1">
            {DOMAINS.map((d) => (
              <option key={d} value={d}>{d}</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-2">
          Outcome
          <select value={current ?? ""} onChange={(e) => { setOutcome(e.target.value); setPicked(null); }} disabled={outcomes.length === 0} className="bg-transparent border border-[var(--hairline)] rounded px-2 py-1">
            {outcomes.map((o) => (
              <option key={o.id} value={o.id}>{o.label} ({o.edges})</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={withdrawn} onChange={() => setWithdrawn(!withdrawn)} />
          Show withdrawn
        </label>
      </div>

      <div className="mt-4 text-[12px]" aria-live="polite">
        {all.isPending && <p className="text-[var(--text-dim)]">Loading evidence…</p>}
        {all.isError && (
          <div role="alert">
            <p>Could not load: {all.error.message}</p>
            <button type="button" className="mt-2" onClick={() => all.refetch()}>Retry</button>
          </div>
        )}
        {all.data && edges.length === 0 && (
          <p>{all.data.reasons[0] ?? "No reviewed evidence for this outcome."}</p>
        )}
        {edges.length > 0 && current && (
          <>
            <div className="overflow-x-auto">
              <table aria-label={`Evidence for ${current}`} className="border-collapse">
                <thead>
                  <tr>
                    {head("exposure", "Exposure")}
                    {head("evidence_type", "Evidence type")}
                    {head("status", "Status")}
                    {head("effect", "Effect")}
                    <th scope="col" className={th}>Interval</th>
                    {head("independent_n", "Independent n")}
                    <th scope="col" className={th}>Challenge</th>
                    <th scope="col" className={th}>Details</th>
                  </tr>
                </thead>
                <tbody>
                  {edges.map((e) => (
                    <tr key={e.key} aria-selected={picked === e.key}>
                      <th scope="row" className="text-left font-normal pr-4">{name(e.exposure)}</th>
                      <td className={td}>{e.evidence_type.replace(/_/g, " ")}</td>
                      <td className={td}>{e.status}{e.opposed_by.length > 0 ? " (opposed)" : ""}</td>
                      <td className={`${td} tabular-nums`}>{fmt(e.effect)}</td>
                      <td className={`${td} tabular-nums`}>{e.interval ? `${fmt(e.interval[0])} to ${fmt(e.interval[1])}` : "n/a"}</td>
                      <td className={`${td} tabular-nums`}>{fmt(e.independent_n)}</td>
                      <td className={td}>{e.challenge.status.replace(/_/g, " ")}</td>
                      <td className={td}>
                        <button type="button" aria-expanded={picked === e.key} onClick={() => setPicked(picked === e.key ? null : e.key)}>
                          {picked === e.key ? "Hide" : "Show"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Drawing edges={edges} outcome={current} />
            {sel && <Detail e={sel} />}
          </>
        )}
        {all.data && all.data.data.unlinked.length > 0 && (
          <details className="mt-4">
            <summary>Unlinked ({all.data.data.unlinked.length})</summary>
            <ul className="mt-1">
              {all.data.data.unlinked.map((u) => (
                <li key={`${u.type}-${u.id}`}>
                  {u.type}: {u.text} — {u.reason}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </div>
  );
}

function Drawing({ edges, outcome }: { edges: GraphEdge[]; outcome: string }) {
  const [ref, width] = useWidth(420);
  const left = Math.round(width * 0.36);
  const right = Math.round(width * 0.71);
  const label = (text: string, px: number) => {
    const limit = Math.max(2, Math.floor(px / 7));
    return text.length > limit ? text.slice(0, limit - 1) + "…" : text;
  };
  const h = Math.max(60, edges.length * 28 + 20);
  const summary = `${edges.length} link${edges.length === 1 ? "" : "s"} into ${name(outcome)}; the table above lists each one.`;
  return (
    <figure className="mt-4">
      <div ref={ref} className="lf-network">
        <svg width={width} height={h} role="img" aria-label={summary}>
          {edges.map((e, i) => {
            const y = 20 + i * 28;
            return (
              <g key={e.key}>
                <text x={4} y={y + 4} fill="currentColor"><title>{name(e.exposure)}</title>{label(name(e.exposure), left - 12)}</text>
                <line x1={left} y1={y} x2={right} y2={h / 2} stroke={STATUS_COLOR[e.status] ?? "currentColor"} strokeWidth={1.5} strokeDasharray={DASH[e.evidence_type]} />
              </g>
            );
          })}
          <circle cx={right} cy={h / 2} r={4} fill="var(--series-3)" />
          <text x={right + 9} y={h / 2 + 4} fill="currentColor"><title>{name(outcome)}</title>{label(name(outcome), width - right - 10)}</text>
        </svg>
      </div>
      <figcaption className="text-[10.5px] text-[var(--text-dim)]">
        {summary} Line style shows evidence type (solid randomized, long dash fixed block, dotted observational); color shows status. A line is a studied link, not a mechanism.
      </figcaption>
    </figure>
  );
}

function Detail({ e }: { e: GraphEdge }) {
  const pendingOnly = e.protocol !== null;
  return (
    <section aria-label="Selected evidence" className="mt-4 space-y-2">
      <h3>{name(e.exposure)} and {name(e.outcome)}</h3>
      {e.question && <p>Question: {e.question}</p>}
      <p>
        Design: {e.design.replace(/_/g, " ")} ({e.temporal.replace(/_/g, " ")}, lag {e.lag}). Source:{" "}
        {e.source_ids.map((s) => `${s.type} ${s.slug ?? s.id}`).join(", ")}.
      </p>
      {pendingOnly ? (
        <p>Pending fixed block. Protocol {e.protocol?.slug}; review on {e.review_on ?? "no date"}. No estimate is shown.</p>
      ) : (
        <p>
          Estimate {fmt(e.effect)} {e.unit ?? "(unit unknown)"}, interval {e.interval ? `${fmt(e.interval[0])} to ${fmt(e.interval[1])}` : "n/a"};
          span {e.date_span.start ?? "unknown"} to {e.date_span.end ?? "unknown"}; adjusted for {e.confounders.join(", ") || "nothing"}.
        </p>
      )}
      {e.prior ? (
        <p>Prior: mean {fmt(e.prior.mean)}, citation {e.prior.citation ?? "missing"}.</p>
      ) : null}
      {e.opposed_by.length > 0 && <p>Another result on this pair points the other way; both stay listed.</p>}
      {e.challenge.objections.length > 0 && (
        <ul aria-label="Objections">
          {e.challenge.objections.map((o) => (
            <li key={o.check}>{o.check} ({o.status}): {o.reason ?? "no reason recorded"}</li>
          ))}
        </ul>
      )}
      {e.withdrawal && <p>Withdrawn {e.withdrawal.date}: {e.withdrawal.reason}</p>}
      {e.decisions.length > 0 && (
        <ul aria-label="Decision history">
          {e.decisions.map((d) => (
            <li key={`${d.at}-${d.kind}`}>{d.at.slice(0, 10)} {d.kind}: {d.title}</li>
          ))}
        </ul>
      )}
      {e.history.length > 0 && (
        <ul aria-label="Result history">
          {e.history.map((h) => (
            <li key={h.result_ids[0]}>
              {h.last_run}: {h.verdict}, effect {fmt(h.effect)} ({h.runs} run{h.runs === 1 ? "" : "s"} on the same data)
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
