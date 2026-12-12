"use client";

import { RoutineButton } from "../_components/routines-palette";
import { clock, minutesBetween, titleLookup } from "../_components/format";
import { useToday } from "../_components/use-today";

export default function MeetingsPage() {
  const { state, q } = useToday();
  if (q.isError) return <p className="st-err" role="alert">Could not load the sample data.</p>;
  if (!state) return <p className="st-sub" role="status">Loading sample data…</p>;
  const ag = state.agenda;
  const titles = titleLookup(state);
  const tz = state.timezone;
  const list = [...ag.current, ...ag.next_two.filter((m) => !ag.current.some((c) => c.occurrence_id === m.occurrence_id))];
  const brief = ag.next_two[0] ?? ag.current[0];
  return (
    <>
      <div className="st-titlerow"><h1 className="st-h1">Meetings</h1><RoutineButton id="standup" label="Standup" /><RoutineButton id="prep" label="Prepare" params={{ query: "Alex" }} /></div>
      <section className="st-block" aria-labelledby="m-now">
        <div className="st-section-head"><h2 id="m-now" className="st-h2">Current window</h2></div>
        <p className="st-day-now" style={{ padding: "12px 0" }}>{ag.headline}</p>
        {ag.free_time_suppressed && <p className="st-warn">Free time hidden: calendar is not current.</p>}
        {ag.open_after_minutes !== null && <p className="st-sub">{ag.open_after_minutes} min open after the next block.</p>}
      </section>
      <section className="st-block" aria-labelledby="m-ag">
        <div className="st-section-head"><h2 id="m-ag" className="st-h2">Agenda</h2></div>
        <ul className="st-list">
          {list.map((m) => (
            <li key={m.occurrence_id}>
              <span className="st-mono">{clock(m.start, tz)}</span> {m.title}{m.tentative ? " (tentative)" : ""}
              <span className="st-sub"> · {minutesBetween(m.start, m.end)} min</span>
            </li>
          ))}
          {list.length === 0 && <li className="st-sub">No more meetings today.</li>}
        </ul>
      </section>
      {brief && (
        <section className="st-block" aria-labelledby="m-brief">
          <div className="st-section-head"><h2 id="m-brief" className="st-h2">Next meeting brief</h2></div>
          <p style={{ padding: "12px 0" }}><strong>{brief.title}</strong> <span className="st-sub">· {clock(brief.start, tz)}</span></p>
          <p className="st-meta">Explicitly linked items</p>
          <ul className="st-list">
            {brief.prep_action_ids.map((id) => <li key={id}>{titles.get(id) ?? id}</li>)}
            {brief.prep_action_ids.length === 0 && <li className="st-sub">Nothing is linked to this meeting.</li>}
          </ul>
        </section>
      )}
      <section className="st-block" aria-labelledby="m-note">
        <div className="st-section-head"><h2 id="m-note" className="st-h2">Private note</h2></div>
        <label htmlFor="m-note-text" className="st-meta">Stays on this page. Never sent to AI. Not saved in this preview.</label>
        <textarea id="m-note-text" className="st-input" rows={3} />
      </section>
    </>
  );
}
