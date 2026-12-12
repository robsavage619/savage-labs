"use client";

import { RoutineButton } from "../_components/routines-palette";
import { useState } from "react";
import { clock, titleLookup } from "../_components/format";
import { useToday } from "../_components/use-today";
import { RoutinesDrafts } from "../_components/routines-drafts";

export default function AskPage() {
  const { state, q } = useToday();
  const [pick, setPick] = useState<string | null>(null);
  if (q.isError) return <p className="st-err" role="alert">Could not load the sample data.</p>;
  if (!state) return <p className="k-panel-q" role="status">Loading sample data…</p>;
  const titles = titleLookup(state);
  const asOf = clock(state.as_of, state.timezone);
  const answers: Record<string, { text: string; ids: string[] }> = {
    "Who is blocked on me?": state.primary?.blocker_count
      ? { text: `${state.primary.affected_person ?? "Someone"} is waiting on "${state.primary.title}" (${state.primary.blocker_count} tickets).`, ids: [state.primary.id] }
      : { text: "No confirmed dependency on you right now. Unassigned review waits are listed in Delivery.", ids: [] },
    "What did I promise Jo?": (() => {
      const mine = state.promises.confirmed.filter((p) => p.recipient === "Jo");
      return mine.length
        ? { text: mine.map((p) => `${p.title}: ${p.deadline.label ?? "no date"}`).join("; "), ids: mine.map((p) => p.action_id) }
        : { text: "No open promises to Jo.", ids: [] };
    })(),
    "What can I do in the time I have?": {
      text: `${state.agenda.headline}. A small step: ${state.primary?.title ?? "nothing is waiting"}. No duration is guaranteed.`,
      ids: state.primary ? [state.primary.id] : [],
    },
  };
  const chosen = pick ? answers[pick] : null;
  return (
    <>
      <div className="st-titlerow"><h1 className="k-question">Ask Stride</h1><RoutineButton id="weekly" label="Weekly update" /></div>
      <p className="k-panel-q">No approved AI provider is connected, so Run is not available. These are labeled sample answers computed from the sample data only.</p>
      <section className="st-block" aria-labelledby="a-q">
        <div className="st-section-head"><h2 id="a-q" className="k-panel-title">Suggested questions</h2></div>
        <ul className="st-list">
          {Object.keys(answers).map((k) => (
            <li key={k}><button type="button" className="st-needs-title" aria-pressed={pick === k} onClick={() => setPick(k)}>{k}</button></li>
          ))}
        </ul>
        <label htmlFor="a-free" className="k-eyebrow">Your question</label>
        <input id="a-free" className="st-input" disabled aria-describedby="a-why" />
        <p id="a-why" className="k-eyebrow">Typing is disabled until a provider is approved.</p>
      </section>
      <section className="st-block" aria-labelledby="a-ans" aria-live="polite">
        <div className="st-section-head"><h2 id="a-ans" className="k-panel-title">Answer</h2></div>
        {chosen ? (
          <div className="k-panel">
            <p className="k-eyebrow volt">Sample answer</p>
            <p>{chosen.text}</p>
            <p className="k-panel-q">As of {asOf} · Evidence: {chosen.ids.map((i) => titles.get(i) ?? i).join(", ") || "none"} · Scope: sample data only</p>
          </div>
        ) : <p className="k-panel-q" style={{ padding: "12px 0" }}>Pick a question.</p>}
      </section>
      <RoutinesDrafts />
    </>
  );
}
