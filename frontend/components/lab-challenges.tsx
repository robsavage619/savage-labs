"use client";

import { useQuery } from "@tanstack/react-query";

// Types and fetch live here until wiring moves them into lib/api.ts (see docs/audits/p3-wiring.md).
type Check = {
  check_id: string;
  status: "pass" | "fragile" | "invalid" | "skipped";
  reason: string | null;
  n: number | null;
  effect: number | null;
  ci_low: number | null;
  ci_high: number | null;
};
export interface ChallengeReport {
  as_of: string;
  status: "ready" | "descriptive" | "insufficient" | "stale" | "blocked";
  reasons: string[];
  counts: { independent_units: number };
  data: {
    slug: string;
    hypothesis_status: string;
    frozen: { spec_hash: string; hash_matches_spec: boolean; exposure: string; outcome: string; expected_sign: string; min_effect: number; adjust: string[]; registered: string };
    retirement: { date: string; reason: string; replacement: string | null } | null;
    simulation_input: boolean;
    multiplicity: { status: string; reason: string };
    checks: Check[];
    cutoff?: string;
    label: "invalid" | "fragile" | "insufficient" | "awaiting_replication" | "replicated";
    replication: { replicated: boolean; independent_results: number };
  };
}

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
async function loadChallenges(slug: string): Promise<ChallengeReport> {
  const res = await fetch(`${BASE}/api/research/challenges/${encodeURIComponent(slug)}`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} challenges/${slug}`);
  return res.json();
}

const LABEL: Record<ChallengeReport["data"]["label"], string> = {
  invalid: "Invalid for the proposed inference",
  fragile: "Fragile",
  insufficient: "Insufficient support",
  awaiting_replication: "Awaiting replication",
  replicated: "Replicated",
};
const th = { textAlign: "left", fontWeight: 500, padding: "4px 12px 4px 0", opacity: 0.7 } as const;
const td = { padding: "4px 12px 4px 0", verticalAlign: "top" } as const;
const fmt = (v: number | null) => (v === null ? "n/a" : v.toFixed(2));

/** Keeps retired evidence out of a list unless asked; the history is hidden, never deleted. */
export function filterRetired<T extends { status: string }>(items: T[], showRetired: boolean): T[] {
  return showRetired ? items : items.filter((i) => i.status !== "retired");
}

export function RetiredEvidenceToggle({ show, onChange }: { show: boolean; onChange: (v: boolean) => void }) {
  return (
    <label style={{ fontSize: 13 }}>
      <input type="checkbox" checked={show} onChange={(e) => onChange(e.target.checked)} /> Show retired evidence
    </label>
  );
}

function Report({ r }: { r: ChallengeReport }) {
  const d = r.data;
  return (
    <div className="ts-card" style={{ display: "grid", gap: 12 }}>
      <p style={{ margin: 0 }}>
        <strong>{LABEL[d.label]}.</strong> {r.counts.independent_units} independent result(s). Frozen spec {d.frozen.spec_hash}
        {d.frozen.hash_matches_spec ? "" : " (does not match the stored spec)"}: {d.frozen.exposure} to {d.frozen.outcome}, expected {d.frozen.expected_sign}, smallest worthwhile effect{" "}
        {d.frozen.min_effect}.
      </p>
      {d.retirement && (
        <p style={{ margin: 0 }}>
          Retired {d.retirement.date}: {d.retirement.reason}
          {d.retirement.replacement ? ` Replacement: ${d.retirement.replacement}.` : " No replacement claim recorded."} Closed; challenges do not reopen it.
        </p>
      )}
      {r.reasons.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {r.reasons.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      )}
      {d.checks.length > 0 && (
        <div style={{ overflowX: "auto" }}>
          <table aria-label="Challenge checks" style={{ borderCollapse: "collapse", fontSize: 13, minWidth: 360 }}>
            <thead>
              <tr>
                {["Check", "Outcome", "n", "B − A (95% range)", "Why"].map((h) => (
                  <th key={h} scope="col" style={th}>
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {d.checks.map((c) => (
                <tr key={c.check_id}>
                  <th scope="row" style={{ ...td, fontWeight: 400, textAlign: "left" }}>
                    {c.check_id.replace(/_/g, " ")}
                  </th>
                  <td style={td}>{c.status}</td>
                  <td style={td}>{c.n ?? "n/a"}</td>
                  <td style={td}>{c.effect === null ? "n/a" : `${fmt(c.effect)} (${fmt(c.ci_low)} to ${fmt(c.ci_high)})`}</td>
                  <td style={td}>{c.reason ?? ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p style={{ margin: 0, fontSize: 13 }}>
        Multiplicity: {d.multiplicity.status}. {d.multiplicity.reason}.{" "}
        {d.simulation_input ? "Reviewed: eligible as a simulation input." : "Unreviewed: excluded from simulation inputs."}
      </p>
    </div>
  );
}

/** Content for a hypothesis detail view; the caller supplies the card header. */
export function LabChallenges({ slug }: { slug: string }) {
  const q = useQuery({ queryKey: ["research-challenges", slug], queryFn: () => loadChallenges(slug), staleTime: 5 * 60 * 1000 });
  if (q.error)
    return (
      <p className="ts-error" role="alert">
        Couldn&apos;t load: {String(q.error)}{" "}
        <button type="button" onClick={() => q.refetch()}>
          Retry
        </button>
      </p>
    );
  if (!q.data) return <div className="ts-skeleton" role="status" aria-label="Loading challenges" style={{ height: 120 }} />;
  if (q.data.data.checks.length === 0)
    return <p>No eligible result to challenge yet. {q.data.reasons.join(" ")}</p>;
  return <Report r={q.data} />;
}
