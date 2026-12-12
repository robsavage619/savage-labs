"use client";

import { clock } from "../_components/format";
import { requestsOf } from "../_components/format";
import { strideActions } from "../_components/store";
import { useToday } from "../_components/use-today";

export default function InboxPage() {
  const { state, q } = useToday();
  if (q.isError) return <p className="st-err" role="alert">Could not load the sample data.</p>;
  if (!state) return <p className="k-panel-q" role="status">Loading sample data…</p>;
  const reqs = requestsOf(state);
  return (
    <>
      <div className="st-titlerow"><h1 className="k-question">Inbox</h1></div>
      <section className="st-block" aria-labelledby="in-reply">
        <div className="st-section-head"><h2 id="in-reply" className="k-panel-title">Needs reply</h2><span className="k-eyebrow">{reqs.length}</span></div>
        {reqs.length === 0 && <p className="k-panel-q" style={{ padding: "12px 0" }}>{state.empty_text ?? "No open requests"}</p>}
        <ul className="st-list">
          {reqs.map((a) => {
            const last = [...a.why.claims].filter((c) => !c.hidden && c.at).sort((x, y) => (y.at ?? "").localeCompare(x.at ?? ""))[0];
            return (
              <li key={a.id}>
                <p><strong>{a.title}</strong></p>
                <p className="k-panel-q">
                  {last ? `Latest: ${last.actor ?? last.source}, ${clock(last.at!, state.timezone)}` : "No readable source"} · {a.deadline.label ?? "No explicit due time"} · Why: {a.why.rank_reason}
                </p>
                {last?.excerpt && <p className="k-panel-q"><q>{last.excerpt}</q></p>}
                <div className="st-row">
                  <button type="button" className="st-ghost" onClick={() => void strideActions.close(a.id)}>Done</button>
                </div>
              </li>
            );
          })}
        </ul>
      </section>
      <section className="st-block" aria-labelledby="in-wait">
        <div className="st-section-head"><h2 id="in-wait" className="k-panel-title">Awaiting response</h2><span className="k-eyebrow">{state.deferred.length}</span></div>
        {state.deferred.length === 0 && <p className="k-panel-q" style={{ padding: "12px 0" }}>None waiting.</p>}
        <ul className="st-list">
          {state.deferred.map((d) => (
            <li key={d.action_id} className="st-row" style={{ justifyContent: "space-between" }}>
              <span>{d.title}<br /><span className="k-panel-q">{d.waiting_on ? `Waiting on ${d.waiting_on} · check back ${d.wake_label}` : `Deferred until ${d.wake_label}`}</span></span>
              <button type="button" className="st-link-btn" onClick={() => void strideActions.bringBack(d.action_id)}>Bring back</button>
            </li>
          ))}
        </ul>
      </section>
      <section className="st-block" aria-labelledby="in-unc">
        <div className="st-section-head"><h2 id="in-unc" className="k-panel-title">Unclassified</h2><span className="k-eyebrow">{state.needs_review_count}</span></div>
        <p className="k-panel-q" style={{ padding: "12px 0" }}>{state.needs_review_count ? "Messages that could not be classified stay here for review." : "Nothing to review."}</p>
      </section>
      <section className="st-block" aria-labelledby="in-fyi">
        <div className="st-section-head"><h2 id="in-fyi" className="k-panel-title">FYIs</h2><span className="k-eyebrow">{state.fyi.count}</span></div>
        <ul className="st-list">
          {state.fyi.groups.map((g) => <li key={g.label}>{g.label} <span className="k-panel-q">· {g.count}</span></li>)}
        </ul>
      </section>
    </>
  );
}
