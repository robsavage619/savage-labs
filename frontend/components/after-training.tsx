"use client";

import "./after-training.css";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { planDate, type ServedPlan } from "@/components/session-decision";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const SHC_KEY = process.env.NEXT_PUBLIC_SHC_KEY ?? "";

/** Body of POST /api/training/feedback (backend/src/shc/api/routers/training_feedback.py, FeedbackIn). */
export interface TrainingFeedback {
  event_key: string;
  kind: "after_action" | "skip" | "do_not_ask_again";
  ask_id?: string | null;
  subject_key?: string | null;
  plan_date?: string | null;
  revision?: number | null;
  movement?: string | null;
  reason?: "busy" | "unavailable" | "discomfort" | "preference" | "other" | null;
  note?: string | null;
}

/** Sends one feedback event; a repeated event_key is idempotent server-side. Throws the server's own message on 4xx/5xx. */
export async function postTrainingFeedback(body: TrainingFeedback): Promise<{ ok: boolean; idempotent: boolean }> {
  const res = await fetch(`${BASE}/api/training/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(SHC_KEY ? { "X-SHC-Key": SHC_KEY } : {}) },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = await res.json().then((j) => (typeof j.detail === "string" ? j.detail : "")).catch(() => "");
    throw new Error(`${res.status}${detail ? ` ${detail}` : ""}`);
  }
  return res.json();
}

const lbs = (v: number | null) => (v == null ? "–" : `${Math.round(v * 10) / 10} lb`);
const verdictText = { drop: "Lower next time", progress: "Step up next time", repeat: "Repeat", no_plan_target: "No plan target" } as const;

/** Planned vs performed for the plan's own session, from the after-action read. */
export function AfterTraining({ p }: { p: ServedPlan }) {
  const ex = p.execution;
  const q = useQuery({ queryKey: ["after-action"], queryFn: api.afterAction, staleTime: 5 * 60 * 1000, enabled: ex?.executed === true });
  const [answer, setAnswer] = useState<null | { ok: boolean; text: string }>(null);
  const [busy, setBusy] = useState(false);
  if (!ex?.executed) return null;
  const date = planDate(p);
  const matchStatus = (ex as { match_status?: string }).match_status;
  const d = q.data;
  const same = d?.session_date === date;
  const noRpe = same && d.exercises.length > 0 && d.exercises.every((e) => e.avg_rpe == null);

  const eventKey = `rpe-missing-${date}-${p.revision ?? "x"}`;
  function skip() {
    setAnswer({ ok: true, text: "Skipped for this view only. Nothing was saved, so it can come back." });
  }
  async function never() {
    setBusy(true);
    try {
      await postTrainingFeedback({ event_key: `${eventKey}-optout`, kind: "do_not_ask_again", subject_key: "rpe_missing" });
      setAnswer({ ok: true, text: "Saved. This question will not be asked again." });
    } catch (e) {
      setAnswer({ ok: false, text: `Not saved: ${e instanceof Error ? e.message : "request failed"}. Try again.` });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="at" aria-labelledby="at-h">
      <header className="at-head">
        <h4 id="at-h">Workout logged{matchStatus === "matched" ? " · matching plan" : ""}</h4>
        <p>
          {ex.sets_done} working sets{ex.prescribed_sets > 0 ? ` of ${ex.prescribed_sets} prescribed` : ""}
          {ex.avg_rpe != null ? ` · average RPE ${ex.avg_rpe.toFixed(1)}` : ""}
          {matchStatus && matchStatus !== "matched" ? ` · match: ${matchStatus.replace(/_/g, " ")}` : matchStatus ? "" : " · plan match not reported"}
        </p>
      </header>
      {q.isError && <p className="at-note" role="alert">Unavailable: the planned-vs-performed read. Details are in the data status above.</p>}
      {q.isPending && <div className="at-skel" aria-busy="true" />}
      {d && !same && <p className="at-note">The latest after-action read is for {d.session_date ?? "no session"}, not this plan, so no comparison is shown.</p>}
      {d && same && !d.has_plan && <p className="at-note">No saved plan was found for this date, so there is nothing to compare against.</p>}
      {d && same && d.has_plan && (
        <table className="at-table">
          <caption className="sr-only">Planned against performed, per lift</caption>
          <thead><tr><th scope="col">Lift</th><th scope="col">Planned</th><th scope="col">Performed</th><th scope="col">Next time</th></tr></thead>
          <tbody>
            {d.exercises.map((e) => (
              <tr key={e.exercise}>
                <th scope="row">{e.exercise}</th>
                <td data-k="Planned">{lbs(e.target_weight_lbs)} × {e.target_reps ?? "–"}{e.target_rpe != null ? ` @ ${e.target_rpe}` : ""}</td>
                <td data-k="Performed">{e.sets}× {lbs(e.actual_weight_lbs)} × {e.avg_reps ?? "–"}{e.avg_rpe != null ? ` @ ${e.avg_rpe}` : " · no RPE"}</td>
                <td data-k="Next time" title={e.reason}>{verdictText[e.verdict]}{e.next_session_lbs != null ? ` · ${lbs(e.next_session_lbs)}` : ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {noRpe && (
        <div className="at-ask">
          <p>No RPE was logged for this session, so effort can&apos;t be compared with the plan.</p>
          <div className="at-act">
            <button className="btn btn-ghost" disabled={busy || answer?.ok === true} onClick={skip}>Skip</button>
            <button className="btn btn-ghost" disabled={busy || answer?.ok === true} onClick={never}>Don&apos;t ask again</button>
          </div>
          <p className="at-note" role="status" aria-live="polite">{answer?.text ?? ""}</p>
        </div>
      )}
    </section>
  );
}
