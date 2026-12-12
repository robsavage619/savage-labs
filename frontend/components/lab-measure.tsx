"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type MeasurementRequest, type MeasurementsReport } from "@/lib/api";

const th = { textAlign: "left", fontWeight: 500, padding: "4px 12px 4px 0", opacity: 0.7 } as const;
const td = { padding: "4px 12px 4px 0" } as const;

const CALL: Record<string, string> = {
  insufficient: "Too few opportunities to say anything yet.",
  burdensome: "Fewer than 75% of opportunities got a valid answer: this question is a burden.",
  feasible_to_propose_longer_study: "At least 75% answered: feasible to propose a longer study. This is not a performance result.",
};

function Feasibility({ r }: { r: MeasurementRequest }) {
  const f = r.feasibility;
  return (
    <p style={{ margin: 0, fontSize: 13 }}>
      {f.valid_answers} valid of {f.eligible_opportunities} opportunities
      {f.rate == null ? "" : ` (${Math.round(f.rate * 100)}%)`}. {CALL[f.call] ?? f.call}
    </p>
  );
}

function Days({ r }: { r: MeasurementRequest }) {
  if (r.days.length === 0) return null;
  return (
    <details style={{ fontSize: 13 }}>
      <summary>Day by day</summary>
      <div style={{ overflowX: "auto" }}>
        <table aria-label="Measurement days" style={{ borderCollapse: "collapse", minWidth: 320 }}>
          <thead>
            <tr>
              {["Date", "Outcome", "Answer", "Note"].map((h) => (
                <th key={h} scope="col" style={th}>
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {r.days.map((d) => (
              <tr key={d.date}>
                <th scope="row" style={{ ...td, fontWeight: 400, textAlign: "left" }}>
                  {d.date}
                </th>
                <td style={td}>{d.status.replace(/_/g, " ")}</td>
                <td style={td}>{d.value ?? "none"}</td>
                <td style={td}>{d.reason ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}

/** Content only: the kit Panel around it supplies the card header. */
export function LabMeasure() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["research-measurements"], queryFn: () => api.researchMeasurements(), staleTime: 60 * 1000, retry: false });
  const refresh = () => qc.invalidateQueries({ queryKey: ["research-measurements"] });
  const decide = useMutation({ mutationFn: (v: { id: string; decision: string }) => api.decideMeasurement(v.id, v.decision), onSuccess: refresh });
  const answer = useMutation({
    mutationFn: (v: { id: string; value: number | null }) => api.answerMeasurement(v.id, v.value),
    onSuccess: refresh,
  });
  const draft = useMutation({ mutationFn: (opportunityId: string) => api.draftMeasurement(opportunityId), onSuccess: refresh });
  const err = decide.error ?? answer.error ?? draft.error;

  if (q.error)
    return (
      <p className="ts-error" role="alert">
        Couldn&apos;t load: {String(q.error)}{" "}
        <button type="button" onClick={() => q.refetch()}>
          Retry
        </button>
      </p>
    );
  if (!q.data) return <div className="ts-skeleton" style={{ height: 120 }} aria-busy="true" />;
  const r: MeasurementsReport = q.data;
  const { prompt, requests, suggestions } = r.data;
  const busy = decide.isPending || answer.isPending || draft.isPending;

  return (
    <div className="ts-card" style={{ display: "grid", gap: 16 }}>
      <p style={{ margin: 0 }}>
        One optional question at a time, for 14 days, then it expires. Nothing here changes your plan, your block or the 04:00 forecast. A day with no answer is unknown.
      </p>
      {prompt && (
        <fieldset style={{ border: "1px solid currentColor", borderRadius: 6, padding: 12 }}>
          <legend>{prompt.prompt}</legend>
          <p style={{ margin: "0 0 8px", fontSize: 13 }}>
            {prompt.unit}. Answer before your lift; skipping is fine. Open until {prompt.ends_on}.
          </p>
          <div role="group" aria-label="Answer from 0 to 10" style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
            {Array.from({ length: prompt.max - prompt.min + 1 }, (_, i) => prompt.min + i).map((n) => (
              <button key={n} type="button" disabled={busy} onClick={() => answer.mutate({ id: prompt.request_id, value: n })} aria-label={`${n}`}>
                {n}
              </button>
            ))}
            <button type="button" disabled={busy} onClick={() => answer.mutate({ id: prompt.request_id, value: null })}>
              Skip today
            </button>
          </div>
        </fieldset>
      )}
      {requests.length === 0 ? (
        <p style={{ margin: 0 }}>No measurement request exists. That is a valid state.</p>
      ) : (
        requests.map((x) => (
          <section key={x.id} aria-label={`Request ${x.prompt}`} style={{ display: "grid", gap: 8 }}>
            <h4 style={{ margin: 0 }}>
              {x.prompt} <span style={{ fontWeight: 400, fontSize: 13 }}>({x.state})</span>
            </h4>
            <p style={{ margin: 0, fontSize: 13 }}>
              {x.unit}. {x.starts_on ? `Window ${x.starts_on} to ${x.ends_on}.` : "Not started: needs your approval."}
            </p>
            <div style={{ display: "flex", gap: 8 }}>
              {x.state === "draft" && (
                <>
                  <button type="button" disabled={busy} onClick={() => decide.mutate({ id: x.id, decision: "accept" })}>
                    Accept
                  </button>
                  <button type="button" disabled={busy} onClick={() => decide.mutate({ id: x.id, decision: "decline" })}>
                    Decline
                  </button>
                </>
              )}
              {x.state === "accepted" && (
                <button type="button" disabled={busy} onClick={() => decide.mutate({ id: x.id, decision: "stop" })}>
                  Stop now
                </button>
              )}
            </div>
            <Feasibility r={x} />
            <Days r={x} />
          </section>
        ))
      )}
      {suggestions.length > 0 && (
        <section aria-label="Suggested requests">
          <h4 style={{ margin: "0 0 4px" }}>From the Research Director</h4>
          <ul style={{ margin: 0, paddingLeft: 18, fontSize: 13 }}>
            {suggestions.map((s) => (
              <li key={s.slug}>
                {s.draft_request}{" "}
                {s.can_draft && s.opportunity_id ? (
                  <button type="button" disabled={busy} onClick={() => draft.mutate(s.opportunity_id as string)}>
                    Create draft
                  </button>
                ) : (
                  "(needs a review before it can be drafted)"
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {err && (
        <p className="ts-error" role="alert">
          {String(err)}
        </p>
      )}
    </div>
  );
}
