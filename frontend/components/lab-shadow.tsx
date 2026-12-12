"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api, type ShadowReport } from "@/lib/api";

const TARGETS = [
  { id: "completion_verified_pct", label: "Plan completion" },
  { id: "lnhrv_dev_pct", label: "Next-morning HRV" },
] as const;
const WINDOWS = [30, 90, 180, 365] as const;
const ARM_LABEL: Record<string, string> = {
  mean: "Average",
  last: "Last value",
  compact: "Prior value + weekday",
  court: "+ yesterday's court",
  physiology: "+ HRV, RHR, sleep",
};
const f = (v: number | null | undefined, d = 2) => (v == null ? "n/a" : v.toFixed(d));
const th = { textAlign: "left", fontWeight: 500, padding: "4px 12px 4px 0", opacity: 0.7 } as const;
const td = { padding: "4px 12px 4px 0" } as const;

function Report({ r }: { r: ShadowReport }) {
  const d = r.data;
  const primary = d.contrasts.court_vs_compact_primary;
  return (
    <div style={{ display: "grid", gap: 12 }}>
      {r.reasons.length > 0 && <p style={{ margin: 0 }}>{r.reasons.join(" ")}</p>}
      <div style={{ overflowX: "auto" }}>
        <table aria-label="Shadow Coach accuracy by model" style={{ borderCollapse: "collapse", fontSize: 13, minWidth: 360 }}>
          <thead>
            <tr>
              {["Model", "Scored / issued", "MAE", "RMSE", "Bias"].map((h) => (
                <th key={h} scope="col" style={th}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {Object.entries(d.arms).map(([k, a]) => (
              <tr key={k}>
                <th scope="row" style={{ ...td, fontWeight: 400, textAlign: "left" }}>
                  {ARM_LABEL[k] ?? k}
                </th>
                <td style={td}>
                  {a.coverage.scored} / {a.coverage.issued}
                </td>
                <td style={td}>{f(a.paired.mae)}</td>
                <td style={td}>{f(a.paired.rmse)}</td>
                <td style={td}>{f(a.paired.bias)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p style={{ margin: 0, fontSize: 13 }}>
        Errors use the {r.counts.eligible} dates every model scored. Court vs prior value on {primary.paired_dates} shared dates: mean absolute error
        difference {f(primary.mean_abs_error_diff)} (negative favors the court model).
      </p>
      <p style={{ margin: 0, fontSize: 13 }}>
        Review {d.review.review_on ? `on ${d.review.review_on}` : "starts after the first forecast"}: {d.review.verdict.replace(/_/g, " ")}.{" "}
        {Object.entries(d.review.gates_unmet).map(([k, g]) => `${k.replace(/_/g, " ")} ${g.have}/${g.need}`).join("; ")}
        {d.outcome_revisions > 0 ? ` ${d.outcome_revisions} outcome correction(s).` : ""} {d.review.note}
      </p>
    </div>
  );
}

/** Content only: sits under the forecast desk. Prediction contest, not a coaching change. */
export function ShadowCompare() {
  const [target, setTarget] = useState<string>(TARGETS[0].id);
  const [window, setWindow] = useState<number>(90);
  const q = useQuery({ queryKey: ["research-shadow", target, window], queryFn: () => api.researchShadow(target, window), staleTime: 5 * 60 * 1000 });
  return (
    <section aria-label="Shadow Coach comparison" style={{ marginTop: 24, display: "grid", gap: 12 }}>
      <h3 style={{ margin: 0 }}>Compare: does yesterday&apos;s court time help predict today?</h3>
      <div role="group" aria-label="Target" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {TARGETS.map((t) => (
          <button key={t.id} type="button" aria-pressed={target === t.id} onClick={() => setTarget(t.id)}>
            {t.label}
          </button>
        ))}
        <label>
          Window{" "}
          <select value={window} onChange={(e) => setWindow(Number(e.target.value))}>
            {WINDOWS.map((w) => (
              <option key={w} value={w}>
                {w} days
              </option>
            ))}
          </select>
        </label>
      </div>
      {q.error ? (
        <p className="ts-error" role="alert">
          Couldn&apos;t load: {String(q.error)}{" "}
          <button type="button" onClick={() => q.refetch()}>
            Retry
          </button>
        </p>
      ) : !q.data ? (
        <div className="ts-skeleton" style={{ height: 160 }} />
      ) : (
        <Report r={q.data} />
      )}
    </section>
  );
}
