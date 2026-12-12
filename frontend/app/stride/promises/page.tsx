"use client";

import type { PromiseRow } from "@/lib/stride-api";
import { dueText } from "../_components/format";
import { strideActions, useStrideLocal } from "../_components/store";
import { useToday } from "../_components/use-today";

export default function PromisesPage() {
  const { state, q } = useToday();
  const local = useStrideLocal();
  if (q.isError) return <p className="st-err" role="alert">Could not load the sample data.</p>;
  if (!state) return <p className="st-sub" role="status">Loading sample data…</p>;
  const today = state.local_date;
  const open = state.promises.confirmed;
  const overdue = open.filter((r) => r.deadline.overdue);
  const dueToday = open.filter((r) => !r.deadline.overdue && (r.deadline.on_date === today || (r.deadline.instant && r.deadline.minutes_remaining !== null && new Date(r.deadline.instant).toLocaleDateString("en-CA", { timeZone: state.timezone }) === today)));
  const upcoming = open.filter((r) => !overdue.includes(r) && !dueToday.includes(r));
  const row = (r: PromiseRow, doneRow = false) => (
    <li key={r.action_id} className={`st-promise${doneRow ? " st-promise-done" : ""}`}>
      <input id={`pp-${r.action_id}`} type="checkbox" className="st-check" checked={doneRow} onChange={() => strideActions.toggleComplete(r.action_id)} />
      <label htmlFor={`pp-${r.action_id}`}>
        <span className="st-promise-title">{r.title}</span>
        <span className="st-sub" style={{ display: "block" }}>
          {[r.recipient && `To ${r.recipient}`, dueText(r.deadline) ?? "No date", `Source: ${r.origin === "manual" ? "added by you" : "your message"}`].filter(Boolean).join(" · ")}
        </span>
      </label>
    </li>
  );
  const group = (id: string, title: string, rows: React.ReactNode[], empty: string) => (
    <section className="st-block" aria-labelledby={id}>
      <div className="st-section-head"><h2 id={id} className="st-h2">{title}</h2><span className="st-meta">{rows.length}</span></div>
      {rows.length ? <ul>{rows}</ul> : <p className="st-sub" style={{ padding: "12px 0" }}>{empty}</p>}
    </section>
  );
  return (
    <>
      <div className="st-titlerow"><h1 className="st-h1">Promises</h1></div>
      {group("p-over", "Overdue", overdue.map((r) => row(r)), "None overdue.")}
      {group("p-today", "Today", dueToday.map((r) => row(r)), "Nothing due today.")}
      {group("p-wait", "Waiting on others", state.deferred.filter((d) => d.waiting_on).map((d) => <li key={d.action_id}>{d.title} · {d.waiting_on}</li>), "Nothing waiting.")}
      {group("p-up", "Upcoming", upcoming.map((r) => row(r)), "Nothing upcoming.")}
      {group("p-poss", "Possible promises", state.promises.suggestions.map((s) => (
        <li key={s.action_id}><q>{s.supporting_words}</q><p className="st-sub">{[s.recipient && `To ${s.recipient}`, s.deadline.label, s.ambiguity].filter(Boolean).join(" · ")}</p><p className="st-meta">Confirm, edit and dismiss are not enabled in this preview.</p></li>
      )), "No suggestions to check.")}
      {group("p-cap", "Captured on this device", local.captures.map((c) => <li key={c.id}>{c.text}<span className="st-sub"> · no date</span></li>), "Nothing captured yet. Press C to capture.")}
      {group("p-done", "Completed", state.promises.completed.map((r) => row(r, true)), "Nothing completed yet.")}
    </>
  );
}
