"use client";

import { Suspense } from "react";
import { useToday } from "../_components/use-today";
import { stamp } from "../_components/format";
import { strideActions } from "../_components/store";
import { RoutineButton } from "../_components/routines-palette";
import { PlanMyDay } from "../_components/plan-day";
import { Day, Decision, Needs, Promises, TeamFlow } from "../_components/today-parts";

function Since({ s }: { s: NonNullable<ReturnType<typeof useToday>["state"]>["since"] }) {
  if (s.state !== "valid") return null;
  return (
    <details className="st-secondary-only">
      <summary className="st-sub">{s.label}</summary>
      {s.resume_note && <p>Resume with: {s.resume_note}</p>}
      {[["Needs a decision", s.need_decision], ["Moved forward", s.moved_forward]].map(([h, list]) => (
        <div key={h as string}><h3 className="st-meta">{h as string}</h3>
          <ul>{(list as typeof s.need_decision).map((c) => <li key={c.text}>{c.text}</li>)}</ul></div>
      ))}
      <h3 className="st-meta">Still waiting</h3>
      <ul>{s.still_waiting.map((w) => <li key={w.entity_id}>{w.text}</li>)}</ul>
      {s.coverage_warnings.map((w) => <p key={w} className="st-warn">{w}</p>)}
      <button type="button" className="st-ghost" onClick={() => void strideActions.review()}>Mark reviewed</button>
    </details>
  );
}

function TodayBody() {
  const { state, q, local } = useToday();
  if (q.isError) return <p className="st-err" role="alert">Could not load the sample data. Is the API running?</p>;
  if (!state || !local) return <p className="st-sub" role="status">Loading sample data…</p>;
  return (
    <>
      <div className="st-titlerow">
        <h1 className="st-h1">Today</h1>
        <p className="st-stamp">{stamp(state)}</p>
        <RoutineButton id="morning" label="Start day" />
        <RoutineButton id="catchup" label="Since you last checked" />
        <RoutineButton id="shutdown" label="Close the day" />
      </div>
      {state.woken.length > 0 && (
        <div className="st-warn" role="status">
          {state.woken.map((id) => (
            <p key={id}>
              Follow-up due: {[state.primary, ...state.secondary, ...state.more].find((x) => x?.id === id)?.title ?? id}{" "}
              <button type="button" className="st-link-btn" onClick={() => void strideActions.acknowledgeWake(id)}>Got it</button>
            </p>
          ))}
        </div>
      )}
      <div className="st-grid">
        <div className="st-decision-area">
          <p className="st-nowline">{state.agenda.headline}</p>
          {state.primary ? (
            <Decision key={state.primary.id} state={state} a={state.primary} local={local} />
          ) : (
            <section className="st-decision"><div className="st-track" aria-hidden="true" />
              <h2 className="st-dtitle">{state.empty_text ?? "Nothing needs you"}</h2>
            </section>
          )}
          <Since s={state.since} />
        </div>
        <div className="st-day-area"><Day state={state} /></div>
        <div className="st-needs-area"><Needs state={state} /></div>
        <div className="st-promises-area"><Promises state={state} /></div>
      </div>
      <PlanMyDay />
      <TeamFlow state={state} />
      {state.since.state === "first_run" && (
        <p className="st-meta">
          {state.since.label}{" "}
          <button type="button" className="st-link-btn" onClick={() => void strideActions.review()}>Start tracking</button>
        </p>
      )}
    </>
  );
}

export default function TodayPage() {
  return <Suspense fallback={<p className="st-sub">Loading…</p>}><TodayBody /></Suspense>;
}
