"use client";

import { useQuery } from "@tanstack/react-query";
import { api, type CoverageReport } from "@/lib/api";

const REASON_LABEL: Record<string, string> = {
  no_session: "No session recorded",
  orphan_plan: "Plan row missing",
  wrong_day: "Linked to the wrong day",
  non_hevy_copy: "Not the Hevy record",
  empty_session: "No working sets",
  completion_out_of_range: "Completion outside 0-100",
  plan_edited_after_start: "Plan written after the session began",
  duplicate_link: "Workout linked twice",
  exercise_unverified: "Exercises can't be matched",
  exercise_mismatch: "No planned lift was done",
};

const th = { textAlign: "left", fontWeight: 500, padding: "4px 12px 4px 0", opacity: 0.7 } as const;
const td = { padding: "4px 12px 4px 0" } as const;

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
            <tr key={String(r[0])}>
              {r.map((c, i) => (i === 0 ? <th key={i} scope="row" style={{ ...td, fontWeight: 400, textAlign: "left" }}>{c}</th> : <td key={i} style={td}>{c}</td>))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Report({ c }: { c: CoverageReport }) {
  const d = c.data;
  const excluded = Object.entries(c.counts.excluded_by_reason).filter(([, n]) => n > 0);
  return (
    <div className="ts-card" style={{ display: "grid", gap: 16 }}>
      <p style={{ margin: 0 }}>
        <strong>{c.counts.eligible}</strong> of {c.counts.raw} adherence rows are verified sessions ({d.reconciliation.excluded} excluded).{" "}
        {d.completion_verified_in_window} fall in the last {d.window_days} days. Status: {c.status}.
      </p>
      {c.reasons.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {c.reasons.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
      )}
      {excluded.length > 0 && (
        <Table label="Excluded sessions by first failed rule" head={["Reason", "Rows"]} rows={excluded.map(([k, n]) => [REASON_LABEL[k] ?? k, n])} />
      )}
      <Table
        label="Source coverage"
        head={["Source", "First", "Last", `Dates in ${d.window_days} d`, "Missing"]}
        rows={c.sources.map((s) => [s.key, s.first_date ?? "none", s.last_date ?? "none", s.valid_dates, c.counts.missing[s.key] ?? 0])}
      />
      <p style={{ margin: 0, fontSize: 13 }}>
        Weekly e1RM rollup:{" "}
        {d.weekly_e1rm.rollup_through_week
          ? `through the week of ${d.weekly_e1rm.rollup_through_week}; latest lift ${d.weekly_e1rm.latest_lift_date ?? "none"}${d.weekly_e1rm.stale ? `, ${d.weekly_e1rm.weeks_behind} week(s) behind` : ", current"}.`
          : "no rollup rows."}
      </p>
      <p style={{ margin: 0, fontSize: 13 }}>
        Sleep night_date: {d.sleep_night_date.night_date_differs_from_wake_date} of {d.sleep_night_date.rows_with_wake_time} nights differ from the wake date. {d.sleep_night_date.basis}.
      </p>
      <p style={{ margin: 0, fontSize: 13 }}>
        Court: {d.court.recorded_dates} recorded days. Feed coverage is {d.court.feed_coverage}, so a day with none recorded is not a rest day.
      </p>
    </div>
  );
}

/** Content only: the kit Panel around it supplies the card header. */
export function CoverageAudit() {
  const q = useQuery({ queryKey: ["research-coverage", 90], queryFn: () => api.researchCoverage(90), staleTime: 5 * 60 * 1000 });
  if (q.error)
    return (
      <p className="ts-error" role="alert">
        Couldn&apos;t load: {String(q.error)}{" "}
        <button type="button" onClick={() => q.refetch()}>
          Retry
        </button>
      </p>
    );
  if (!q.data) return <div className="ts-skeleton" style={{ height: 160 }} />;
  return <Report c={q.data} />;
}
