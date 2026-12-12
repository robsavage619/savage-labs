"use client";

import { useQuery } from "@tanstack/react-query";
import { api, type DirectorReport } from "@/lib/api";

const th = { textAlign: "left", fontWeight: 500, padding: "4px 12px 4px 0", opacity: 0.7 } as const;
const td = { padding: "4px 12px 4px 0", verticalAlign: "top" } as const;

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

const dash = (v: string | number | null | undefined) => (v === null || v === undefined ? "unknown" : String(v));

function Report({ r }: { r: DirectorReport }) {
  const d = r.data;
  return (
    <div className="ts-card" style={{ display: "grid", gap: 16 }}>
      <p style={{ margin: 0 }}>
        <strong>{r.counts.eligible}</strong> candidate(s) pass the screen as of {r.as_of}. These are suggestions, not running studies; nothing here
        enrolls or starts anything.
      </p>
      {r.reasons.length > 0 && (
        <ul style={{ margin: 0, paddingLeft: 18 }}>
          {r.reasons.map((x) => (
            <li key={x}>{x}</li>
          ))}
        </ul>
      )}
      {d.top.length > 0 && (
        <Table
          label="Top candidates"
          head={["Candidate", "Score", "Effort (min)", "What would change?", "Evidence needed", "Blocker"]}
          rows={d.top.map((c) => [
            c.slug,
            dash(c.score?.value),
            dash(c.effort?.projected_minutes),
            dash(c.what_would_change),
            dash(c.evidence_needed),
            c.blocker ?? "none",
          ])}
        />
      )}
      {d.parked.length > 0 && (
        <Table
          label="Parked designs"
          head={["Design", "Why parked", "Draft request"]}
          rows={d.parked.map((c) => [c.slug, dash(c.blocker), c.draft_request ?? "none"])}
        />
      )}
      {d.needs_design.length > 0 && (
        <Table label="Leads that need a design" head={["Lead", "Status"]} rows={d.needs_design.map((c) => [c.slug, "needs design, no score"])} />
      )}
      {d.waiting_studies.length > 0 && (
        <Table
          label="Approved studies waiting for a lane"
          head={["Study", "Queue position", "Lane", "Advisory screen"]}
          rows={d.waiting_studies.map((c) => [c.slug, dash(c.queue_position), dash(c.lane?.why), dash(c.advisory_gate)])}
        />
      )}
      <p style={{ margin: 0, fontSize: 13 }}>
        Running now: {d.running.length ? d.running.map((x) => `${x.slug} (${x.lane})`).join(", ") : "no queued-lane study"}. Monthly block: {d.monthly_block.state}, unchanged by this
        view.
      </p>
      {(d.repeats.length > 0 || d.history.length > 0) && (
        <details>
          <summary>History: closed designs and repeats ({d.history.length + d.repeats.length})</summary>
          <Table
            label="Closed designs"
            head={["Design", "Status", "Reason"]}
            rows={[...d.history.map((h) => [h.slug, h.status, h.reason]), ...d.repeats.map((h) => [h.slug, `repeats ${h.repeats}`, h.reason])]}
          />
        </details>
      )}
    </div>
  );
}

/** Content only: the kit Panel around it supplies the card header. */
export function LabDirector() {
  const q = useQuery({ queryKey: ["research-director"], queryFn: api.researchDirector, staleTime: 5 * 60 * 1000 });
  if (q.error)
    return (
      <p className="ts-error" role="alert">
        Couldn&apos;t load: {String(q.error)}{" "}
        <button type="button" onClick={() => q.refetch()}>
          Retry
        </button>
      </p>
    );
  if (!q.data) return <div className="ts-skeleton" role="status" aria-label="Loading research director" style={{ height: 160 }} />;
  const empty = q.data.counts.raw === 0;
  if (empty) return <p>Nothing proposed, approved or open on any agenda. An empty queue is a valid answer.</p>;
  return <Report r={q.data} />;
}
