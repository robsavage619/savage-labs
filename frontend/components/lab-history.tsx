"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, type PeriodsReport, type PeriodWeek, type PeriodWindow } from "@/lib/api";

const METRICS: { key: string; label: string }[] = [
  { key: "lifting_days", label: "Recorded lifting days" },
  { key: "court_minutes", label: "Recorded court minutes" },
  { key: "completion_verified_pct", label: "Verified completion" },
  { key: "sleep_hours", label: "Main time in bed" },
  { key: "hrv_ms", label: "HRV" },
  { key: "weekly_e1rm", label: "Weekly estimated 1RM (one lift)" },
];
const WEEKS = [4, 8, 12];

const th = { textAlign: "left", fontWeight: 500, padding: "4px 12px 4px 0", opacity: 0.7 } as const;
const td = { padding: "4px 12px 4px 0" } as const;
const field = { display: "grid", gap: 4, fontSize: 13 } as const;

interface Params {
  metric: string;
  weeks: number;
  a: string;
  b: string;
  exercise: string;
  direction: string;
}
const INITIAL: Params = { metric: "hrv_ms", weeks: 8, a: "", b: "", exercise: "", direction: "higher" };

function fmt(v: number | null, unit: string): string {
  return v === null ? "no value" : `${v} ${unit}`;
}

function Table({ label, head, rows }: { label: string; head: string[]; rows: (string | number)[][] }) {
  return (
    <div style={{ overflowX: "auto" }}>
      <table aria-label={label} style={{ borderCollapse: "collapse", fontSize: 13, minWidth: 320 }}>
        <thead>
          <tr>
            {head.map((h) => (
              <th key={h} scope="col" style={th}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.join("|")}>
              {r.map((c, i) =>
                i === 0 ? (
                  <th key={i} scope="row" style={{ ...td, fontWeight: 400, textAlign: "left" }}>
                    {c}
                  </th>
                ) : (
                  <td key={i} style={td}>
                    {c}
                  </td>
                ),
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function weekText(w: PeriodWeek, unit: string): string {
  return w.qualified ? `${w.value} ${unit} (${w.n} obs)` : `gap: ${w.state.replace(/_/g, " ")}`;
}

/** One cell per week; filled = qualified. The text table below carries the same facts. */
function Strip({ name, win, unit }: { name: string; win: PeriodWindow; unit: string }) {
  const q = win.raw.qualified_weeks;
  return (
    <div>
      <div role="img" aria-label={`${name} coverage: ${q} of ${win.raw.weeks} weeks qualify`} style={{ display: "flex", gap: 3 }}>
        {win.weeks.map((w) => (
          <span
            key={w.start}
            title={`${w.start}: ${weekText(w, unit)}`}
            style={{ flex: "1 1 0", minWidth: 8, height: 14, borderRadius: 2, border: "1px solid currentColor", background: w.qualified ? "currentColor" : "transparent", opacity: w.qualified ? 0.8 : 0.35 }}
          />
        ))}
      </div>
      <details style={{ fontSize: 13, marginTop: 4 }}>
        <summary>{name}: weekly detail</summary>
        <Table
          label={`${name} weekly values`}
          head={["Week of", "Value", "Observations", "Source era"]}
          rows={win.weeks.map((w) => [w.start, w.qualified ? `${w.value} ${unit}` : `gap (${w.state.replace(/_/g, " ")})`, w.n, w.era ?? "none"])}
        />
      </details>
    </div>
  );
}

function Report({ r }: { r: PeriodsReport }) {
  const d = r.data;
  const best = d.best_period;
  const dr = d.drift_watch;
  const rows = [
    ["A (baseline)", `${d.a.start} to ${d.a.end}`, fmt(d.a.value, d.unit), `${d.a.raw.qualified_weeks} of ${d.a.raw.weeks}`, d.a.raw.observations, d.a.eras.join(", ") || "none"],
    ["B (comparison)", `${d.b.start} to ${d.b.end}`, fmt(d.b.value, d.unit), `${d.b.raw.qualified_weeks} of ${d.b.raw.weeks}`, d.b.raw.observations, d.b.eras.join(", ") || "none"],
  ];
  return (
    <div style={{ display: "grid", gap: 16 }}>
      <p style={{ margin: 0 }}>
        {d.label}
        {d.exercise ? ` (${d.exercise})` : ""}: median of qualifying weekly values per window. Status: {r.status}. Descriptive only.
      </p>
      {r.reasons.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {r.reasons.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      )}
      <Table label="Windows compared" head={["Window", "Dates", "Weekly median", "Weeks qualifying", "Observations", "Source era"]} rows={rows} />
      <Strip name="A" win={d.a} unit={d.unit} />
      <Strip name="B" win={d.b} unit={d.unit} />
      <p style={{ margin: 0 }}>
        {d.delta.absolute === null
          ? `No difference shown: ${d.delta.reason ?? "not comparable"}.`
          : `B minus A: ${d.delta.absolute} ${d.unit}${d.delta.relative_pct === null ? " (relative change needs a positive baseline)" : `, ${d.delta.relative_pct}% of A`}.`}{" "}
        {d.delta.noise &&
          (d.delta.noise.band === null
            ? (d.delta.noise.reason ?? "")
            : `Noise band ±${d.delta.noise.band} ${d.unit}: the difference is ${d.delta.noise.within_noise ? "inside" : "outside"} it.`)}
      </p>
      <section aria-label="Best period">
        <h4 style={{ margin: "0 0 4px" }}>Best {best.window_weeks}-week period ({best.direction} is better)</h4>
        <p style={{ margin: "0 0 8px", fontSize: 13 }}>
          {best.label}. {best.windows_searched} windows searched, {best.eligible} eligible
          {best.skipped.incompatible_era > 0 ? `, ${best.skipped.incompatible_era} mixed eras` : ""}
          {best.skipped.insufficient_coverage > 0 ? `, ${best.skipped.insufficient_coverage} short on coverage` : ""}.
        </p>
        {best.top.length > 0 ? (
          <Table label="Best periods" head={["Ends", "Starts", `Weekly median (${d.unit})`, "Weeks qualifying", "Era"]} rows={best.top.map((t) => [t.end, t.start, t.value, `${t.qualified_weeks} of ${best.window_weeks}`, t.era])} />
        ) : (
          <p style={{ margin: 0, fontSize: 13 }}>{best.reason ?? "No eligible window."}</p>
        )}
      </section>
      <section aria-label="Forecast drift watch">
        <h4 style={{ margin: "0 0 4px" }}>Forecast drift ({dr.metric})</h4>
        <p style={{ margin: 0, fontSize: 13 }}>
          {dr.change === null
            ? `${dr.reason ?? "Not enough scored weeks"}: ${dr.recent_scored_weeks} recent, ${dr.prior_scored_weeks} prior.`
            : `Mean absolute error ${dr.prior_mae} before, ${dr.recent_mae} in the last ${8} weeks (change ${dr.change}).`}{" "}
          {dr.source_changed ? `Source changed in this span (${dr.source_eras.join(", ")}): rule that out first. ` : ""}
          {dr.note}.
        </p>
      </section>
      <p style={{ margin: 0, fontSize: 12, opacity: 0.7 }}>
        As of {r.as_of}. {r.counts.independent_units} qualifying weeks, {r.counts.missing.weeks ?? 0} gap weeks across both windows. A gap is unknown, never zero.
      </p>
    </div>
  );
}

/** Content only: the kit Panel around it supplies the card header. */
export function LabHistory() {
  const [draft, setDraft] = useState<Params>(INITIAL);
  const [applied, setApplied] = useState<Params>(INITIAL);
  const needsLift = applied.metric === "weekly_e1rm";
  const q = useQuery({
    queryKey: ["research-periods", applied],
    queryFn: () => api.researchPeriods(applied),
    enabled: !needsLift || applied.exercise.trim() !== "",
    staleTime: 5 * 60 * 1000,
    retry: false,
  });
  const set = <K extends keyof Params>(k: K, v: Params[K]) => setDraft((p) => ({ ...p, [k]: v }));
  const dates = (draft.a === "") !== (draft.b === "");

  return (
    <div className="ts-card" style={{ display: "grid", gap: 16 }}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!dates) setApplied(draft);
        }}
        style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}
      >
        <label style={field}>
          Metric
          <select value={draft.metric} onChange={(e) => set("metric", e.target.value)}>
            {METRICS.map((m) => (
              <option key={m.key} value={m.key}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
        {draft.metric === "weekly_e1rm" && (
          <label style={field}>
            Exercise
            <input type="text" value={draft.exercise} maxLength={80} onChange={(e) => set("exercise", e.target.value)} />
          </label>
        )}
        <label style={field}>
          Weeks per window
          <select value={draft.weeks} onChange={(e) => set("weeks", Number(e.target.value))}>
            {WEEKS.map((w) => (
              <option key={w} value={w}>
                {w}
              </option>
            ))}
          </select>
        </label>
        <label style={field}>
          Window A starts (Monday)
          <input type="date" value={draft.a} onChange={(e) => set("a", e.target.value)} />
        </label>
        <label style={field}>
          Window B starts (Monday)
          <input type="date" value={draft.b} onChange={(e) => set("b", e.target.value)} />
        </label>
        <label style={field}>
          Better is
          <select value={draft.direction} onChange={(e) => set("direction", e.target.value)}>
            <option value="higher">higher</option>
            <option value="lower">lower</option>
          </select>
        </label>
        <button type="submit" disabled={dates}>
          Compare
        </button>
      </form>
      <p style={{ margin: 0, fontSize: 12, opacity: 0.7 }} aria-live="polite">
        {dates ? "Give both dates, or leave both empty for the last two complete windows." : "Empty dates mean the last two complete windows."}
      </p>
      {needsLift && applied.exercise.trim() === "" ? (
        <p style={{ margin: 0 }}>Name one exercise to compare its weekly estimated 1RM.</p>
      ) : q.error ? (
        <p className="ts-error" role="alert">
          Couldn&apos;t load: {String(q.error)}{" "}
          <button type="button" onClick={() => q.refetch()}>
            Retry
          </button>
        </p>
      ) : !q.data ? (
        <div className="ts-skeleton" style={{ height: 160 }} aria-busy="true" />
      ) : (
        <Report r={q.data} />
      )}
    </div>
  );
}
