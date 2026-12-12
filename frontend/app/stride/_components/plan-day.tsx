"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { writeJson } from "./routines-run";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

interface Move { id: string; task_id: string; start: string; end: string; minutes: number; reason: string }
interface Conflict { task_id: string; kind: string; text: string; split_options: number[][]; draft: string | null }
interface PlanBody {
  label: string;
  plan: {
    status: "ok" | "calendar_stale";
    free_minutes: number | null;
    largest_block: number | null;
    known_effort: number;
    excess_effort: number | null;
    moves: Move[];
    conflicts: Conflict[];
    unestimated: string[];
    summary: string;
  };
  tasks: { id: string; title: string; estimate_minutes: number | null }[];
}

const hhmm = (iso: string) => new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: "America/Los_Angeles" });

/** Plan my day: free blocks, previewed moves with reasons, apply selected, undo the batch. */
export function PlanMyDay() {
  const qc = useQueryClient();
  const [picked, setPicked] = useState<string[]>([]);
  const [batch, setBatch] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const q = useQuery({
    queryKey: ["stride", "plan"],
    queryFn: async () => {
      const r = await fetch(`${BASE}/api/stride/plan`, { cache: "no-store" });
      if (!r.ok) throw new Error(`The local service answered ${r.status}.`);
      return (await r.json()) as PlanBody;
    },
    retry: false,
  });
  const apply = useMutation({
    mutationFn: () => {
      const id = `batch-${crypto.randomUUID()}`;
      setBatch(id);
      return writeJson<{ batch: { conflicts: string[] } }>("plan/apply", { selected: picked, batch_id: id });
    },
    onSuccess: (r) => { setNote(r.batch.conflicts.length ? `Not applied: ${r.batch.conflicts.join("; ")}` : "Applied the selected moves. No calendar event changed."); void qc.invalidateQueries({ queryKey: ["stride", "plan"] }); },
  });
  const undo = useMutation({
    mutationFn: () => writeJson<{ conflicts: string[] }>("plan/undo", { batch_id: batch }),
    onSuccess: (r) => { setBatch(null); setNote(r.conflicts.length ? `Undone, with conflicts: ${r.conflicts.join("; ")}` : "Undone. Other edits were kept."); void qc.invalidateQueries({ queryKey: ["stride", "plan"] }); },
  });
  const p = q.data?.plan;
  const toggle = (id: string) => setPicked((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  return (
    <section id="plan-my-day" aria-label="Plan my day">
      <h2 className="k-panel-title">Plan my day</h2>
      <p className="k-eyebrow">Sample data · fictional · not live. Moves are previews: nothing changes until you apply, and Outlook is never edited.</p>
      <div aria-live="polite">
        {q.isPending && <p>Loading plan…</p>}
        {q.isError && (
          <p role="alert">Could not load the plan: {q.error.message} <button type="button" className="st-link-btn" onClick={() => void q.refetch()}>Retry</button></p>
        )}
        {p?.status === "calendar_stale" && <p role="status">{p.summary}</p>}
      </div>
      {p && p.status === "ok" && (
        <>
          <p>
            Free {p.free_minutes} min, largest block {p.largest_block} min. Known effort {p.known_effort} min
            {p.excess_effort ? `, ${p.excess_effort} min over` : ""}. {p.summary}
          </p>
          {p.unestimated.length > 0 && <p>No estimate yet (kept separate): {p.unestimated.join(", ")}.</p>}
          {p.moves.length === 0 ? <p>No moves to preview.</p> : (
            <fieldset>
              <legend>Suggested moves</legend>
              {p.moves.map((m) => (
                <label key={m.id} style={{ display: "flex", gap: 8, minHeight: 44, alignItems: "center" }}>
                  <input type="checkbox" checked={picked.includes(m.id)} onChange={() => toggle(m.id)} />
                  <span>{q.data?.tasks.find((t) => t.id === m.task_id)?.title ?? m.task_id}, {hhmm(m.start)} to {hhmm(m.end)} ({m.minutes} min). <span className="k-panel-q">{m.reason}</span></span>
                </label>
              ))}
            </fieldset>
          )}
          <button type="button" className="st-pill" disabled={picked.length === 0 || apply.isPending} onClick={() => apply.mutate()}>Apply selected ({picked.length})</button>{" "}
          <button type="button" className="st-ghost" disabled={!batch || undo.isPending} onClick={() => undo.mutate()}>Undo last batch</button>
          {p.conflicts.length > 0 && (
            <section aria-label="Conflicts">
              <h3 className="k-eyebrow">Conflicts</h3>
              <ul>
                {p.conflicts.map((c) => (
                  <li key={`${c.task_id}-${c.kind}`}>
                    {c.text}
                    {c.split_options[0] && <> Editable split: {c.split_options[0].join(" + ")} min.</>}
                    {c.draft && <details><summary>Local draft to ask for help</summary><p>{c.draft}</p></details>}
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
      {(apply.isError || undo.isError) && <p role="alert">That did not save: {(apply.error ?? undo.error)?.message}</p>}
      <p role="status">{note}</p>
    </section>
  );
}
