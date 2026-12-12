"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type HealthspanReview, type ReviewMarker } from "@/lib/api";

const th = { textAlign: "left", fontWeight: 500, padding: "4px 12px 4px 0", opacity: 0.7 } as const;
const td = { padding: "4px 12px 4px 0", verticalAlign: "top" } as const;
const field = { display: "grid", gap: 4, fontSize: 13 } as const;

function trendText(m: ReviewMarker): string {
  const t = m.source_trend.trend;
  if (!t) return "no readings";
  if (t.slope_per_30d == null) return `${t.note ?? "not enough readings"} (${t.n} reading${t.n === 1 ? "" : "s"})`;
  return `${t.slope_per_30d} ${m.unit} per 30 d, ${t.note ?? ""} (${t.n} readings)`;
}

function retestText(m: ReviewMarker): string {
  const r = m.next_retest;
  if (!r.due_on) return r.note;
  return r.overdue_days ? `${r.due_on} (${r.overdue_days} d overdue)` : `${r.due_on}`;
}

function MarkerTable({ markers }: { markers: ReviewMarker[] }) {
  return (
    <div style={{ overflowX: "auto" }}>
      <table aria-label="Health markers" style={{ borderCollapse: "collapse", fontSize: 13, minWidth: 720 }}>
        <thead>
          <tr>
            {["Marker", "Domain", "Last observation", "Collection dates", "Trend (current source only)", "Target", "Next retest", "Status"].map((h) => (
              <th key={h} scope="col" style={th}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {markers.map((m) => (
            <tr key={m.marker}>
              <th scope="row" style={{ ...td, fontWeight: 400, textAlign: "left" }}>
                {m.label}
              </th>
              <td style={td}>{m.domain}</td>
              <td style={td}>{m.value == null ? "none" : `${m.value} ${m.unit} on ${m.date}`}</td>
              <td style={td}>{m.collection_dates}</td>
              <td style={td}>
                {trendText(m)}
                {m.source_trend.source_switches > 0 && ` — source changed ${m.source_trend.source_switches}x; line broken`}
              </td>
              <td style={td}>{m.target_provenance}</td>
              <td style={td}>{retestText(m)}</td>
              <td style={td}>{m.status}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function MarkerDetail({ m }: { m: ReviewMarker }) {
  return (
    <details style={{ fontSize: 13 }}>
      <summary>{m.label}: how this is measured</summary>
      <p style={{ margin: "4px 0" }}>
        Method: {m.method}.
        {m.periods_link ? " Comparable across periods in Lab > History (" + m.periods_link.metric + ")." : ""}
      </p>
      {m.unit_conflict_dates.length > 0 && (
        <p style={{ margin: "4px 0" }}>Left out of the trend because the unit differs: {m.unit_conflict_dates.join(", ")}.</p>
      )}
      {m.source_trend.segments.length > 0 && (
        <ul style={{ margin: "4px 0", paddingLeft: 18 }}>
          {m.source_trend.segments.map((s) => (
            <li key={`${s.source}-${s.first_date}`}>
              {s.source}: {s.n} reading{s.n === 1 ? "" : "s"}, {s.first_date} to {s.last_date}
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}

function Categories({ c }: { c: HealthspanReview["data"]["categories"] }) {
  return (
    <section aria-label="Capability categories">
      <h4 style={{ margin: "0 0 4px" }}>Capability</h4>
      <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
        {Object.entries(c).map(([name, v]) => (
          <li key={name}>
            <strong>{name}</strong>:{" "}
            {!v.measured
              ? "not measured"
              : [
                  ...v.markers.map((m) => `${m.label} ${m.value} ${m.unit} (${m.date})`),
                  ...v.tests.filter((t) => t.measured).map((t) => `${t.label}: ${t.tests} test${t.tests === 1 ? "" : "s"}, last ${t.last_date}`),
                ].join("; ")}
            {v.tests.map((t) => (
              <div key={t.key} style={{ opacity: 0.75 }}>
                {t.label}: {t.tests === 0 ? "no tests yet. " : ""}
                {t.protocol}
              </div>
            ))}
          </li>
        ))}
      </ul>
    </section>
  );
}

function Goals({ review }: { review: HealthspanReview }) {
  const qc = useQueryClient();
  const markers = review.data.markers;
  const [label, setLabel] = useState("");
  const [year, setYear] = useState(String(new Date().getFullYear() + 5));
  const [marker, setMarker] = useState("");
  const [value, setValue] = useState("");
  const reg = markers.find((m) => m.marker === marker);
  const refresh = () => qc.invalidateQueries({ queryKey: ["healthspan-review"] });
  const add = useMutation({
    mutationFn: () =>
      api.addCapabilityGoal({
        label,
        horizon_year: Number(year),
        marker: marker || null,
        desired_value: marker && value !== "" ? Number(value) : null,
        unit: marker && value !== "" ? (reg?.unit ?? null) : null,
      }),
    onSuccess: () => {
      setLabel("");
      setValue("");
      refresh();
    },
  });
  const archive = useMutation({ mutationFn: (id: string) => api.archiveCapabilityGoal(id), onSuccess: refresh });
  return (
    <section aria-label="Capability goals" style={{ display: "grid", gap: 8 }}>
      <h4 style={{ margin: 0 }}>Your goals (aspirations, not clinical targets)</h4>
      {review.data.goals.length === 0 ? (
        <p style={{ margin: 0, fontSize: 13 }}>No goals set.</p>
      ) : (
        <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
          {review.data.goals.map((g) => (
            <li key={g.id}>
              {g.label}, by {g.horizon_year}
              {g.desired_value != null ? `: ${g.desired_value} ${g.unit}; now ${g.current_value ?? "no reading"}` : ""}{" "}
              <button type="button" onClick={() => archive.mutate(g.id)} disabled={archive.isPending} aria-label={`Archive goal ${g.label}`}>
                Archive
              </button>
            </li>
          ))}
        </ul>
      )}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          add.mutate();
        }}
        style={{ display: "flex", flexWrap: "wrap", gap: 12, alignItems: "end" }}
      >
        <label style={field}>
          Goal
          <input type="text" value={label} maxLength={120} required onChange={(e) => setLabel(e.target.value)} />
        </label>
        <label style={field}>
          By year
          <input type="number" value={year} min={new Date().getFullYear() + 1} required onChange={(e) => setYear(e.target.value)} />
        </label>
        <label style={field}>
          Linked marker (optional)
          <select value={marker} onChange={(e) => setMarker(e.target.value)}>
            <option value="">none (text and year only)</option>
            {markers.map((m) => (
              <option key={m.marker} value={m.marker}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
        {marker && (
          <label style={field}>
            Desired value{reg ? ` (${reg.unit})` : ""}
            <input type="number" step="any" value={value} onChange={(e) => setValue(e.target.value)} />
          </label>
        )}
        <button type="submit" disabled={add.isPending || label.trim() === ""}>
          Add goal
        </button>
      </form>
      {(add.error || archive.error) && (
        <p className="ts-error" role="alert">
          {String(add.error ?? archive.error)}
        </p>
      )}
    </section>
  );
}

/** Content only: the kit Panel around it supplies the card header. */
export function LabHealthspan() {
  const q = useQuery({ queryKey: ["healthspan-review"], queryFn: () => api.healthspanReview(), staleTime: 5 * 60 * 1000, retry: false });
  if (q.error)
    return (
      <p className="ts-error" role="alert">
        Couldn&apos;t load: {String(q.error)}{" "}
        <button type="button" onClick={() => q.refetch()}>
          Retry
        </button>
      </p>
    );
  if (!q.data) return <div className="ts-skeleton" style={{ height: 160 }} aria-busy="true" />;
  const r = q.data;
  const seen = r.counts.eligible;
  return (
    <div className="ts-card" style={{ display: "grid", gap: 16 }}>
      <p style={{ margin: 0 }}>
        {seen === 0 ? "No marker has a reading yet." : `${seen} of ${r.counts.raw} markers have a reading.`} Status: {r.status}. {r.data.note}
      </p>
      {r.reasons.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {r.reasons.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      )}
      <MarkerTable markers={r.data.markers} />
      <div style={{ display: "grid", gap: 4 }}>
        {r.data.markers.map((m) => (
          <MarkerDetail key={m.marker} m={m} />
        ))}
      </div>
      <Categories c={r.data.categories} />
      <Goals review={r} />
      <p style={{ margin: 0, fontSize: 12, opacity: 0.7 }}>
        As of {r.as_of}. Dates are independent collection days, not analytes. A reading from a different source starts a new trend.
      </p>
    </div>
  );
}
