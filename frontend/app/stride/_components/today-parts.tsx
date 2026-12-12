"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { ActionView, Metric, TodayState } from "@/lib/stride-api";
import { clock, dueText, minutesBetween, sourcesOf, titleLookup } from "./format";
import { focusRequest, strideActions } from "./store";

function done(a: ActionView) {
  if (a.is_promise) strideActions.toggleComplete(a.id);
  else strideActions.close(a.id);
}

export function Decision({ state, a }: { state: TodayState; a: ActionView }) {
  const head = useRef<HTMLHeadingElement>(null);
  const [draft, setDraft] = useState<{ id: string; text: string } | null>(null);
  const [pastDeadline, setPastDeadline] = useState(false);
  const tz = state.timezone;

  useEffect(() => {
    if (focusRequest.pending) {
      focusRequest.pending = false;
      head.current?.focus();
    }
  }, [a.id]);

  const next = state.agenda.current[0] ?? state.agenda.next_two[0];
  const canDefer = !!next && !state.agenda.free_time_suppressed && a.kind !== "pr_review" && !a.is_promise;
  const dl = a.deadline;
  const risk = dl.time_risk;

  function afterMeeting() {
    if (!next) return;
    const late = dl.instant !== null && new Date(next.end) >= new Date(dl.instant);
    if (late && !pastDeadline) return setPastDeadline(true);
    strideActions.defer(a.id, next.end, clock(next.end, tz));
    setPastDeadline(false);
  }

  const sources = sourcesOf(a);
  const drafting = draft?.id === a.id;
  return (
    <section className="st-decision" aria-labelledby="st-primary-title">
      <div className="st-track" aria-hidden="true" />
      <p className={`st-kicker${risk ? " risk" : ""}`}>{a.kicker}</p>
      <h2 id="st-primary-title" ref={head} tabIndex={-1} className="st-dtitle">{a.title}</h2>
      {a.impact && <p className="st-impact">{a.impact}</p>}
      {a.is_promise && <p className="st-kicker st-yourpromise">Your promise</p>}
      {a.source_changed && <p className="st-warn">{a.source_changed}</p>}
      {a.suggestion && <p className="st-sub">Suggestion: {a.suggestion}</p>}
      {dl.conflict.length > 0 && (
        <p className="st-warn">
          Confirm deadline: {dl.conflict.map((c) => clock(c.at, tz)).join(" or ")}
        </p>
      )}
      {state.switch_offer && (
        <p className="st-switch">
          {state.switch_offer.text}{" "}
          <button type="button" className="st-link-btn" onClick={() => { focusRequest.pending = true; strideActions.select(state.switch_offer!.action_id); }}>
            Switch
          </button>
        </p>
      )}
      <details className="st-why">
        <summary>
          <span style={{ whiteSpace: "nowrap" }}>Why this?</span>
          <span className="st-meta">/ {sources.join(" · ") || "Local"}</span>
        </summary>
        <ul>
          <li className="st-sub">Rank: {a.why.rank_reason}{a.why.stale ? " · some evidence is stale" : ""}</li>
          {a.why.claims.map((c) => (
            <li key={c.evidence_id} className="st-claim">
              <span className="st-meta">{c.source}{c.actor ? ` · ${c.actor}` : ""}{c.at ? ` · ${c.observed_only ? "observed " : ""}${clock(c.at, tz)}` : ""}</span>
              <br />
              {c.hidden ? <span className="st-warn">Access revoked · excerpt hidden</span> : <q>{c.excerpt}</q>}
              {c.stale && !c.hidden && <span className="st-stale"> · stale</span>}
              {!c.hidden && <span className="st-sample-link" title="Sample record, not a live link"> · {c.source} sample link</span>}
            </li>
          ))}
        </ul>
      </details>
      <div className="st-actions">
        {!a.is_promise && (
          <button type="button" className="st-pill" onClick={() => setDraft(drafting ? null : { id: a.id, text: "" })}>
            Draft reply
          </button>
        )}
        {canDefer && <button type="button" className="st-ghost" onClick={afterMeeting}>{pastDeadline ? "Defer anyway" : "After standup"}</button>}
        <button type="button" className="st-ghost" onClick={() => done(a)}>Done</button>
      </div>
      {pastDeadline && <p className="st-warn">This wakes at or after the deadline. Press again to defer anyway.</p>}
      {drafting && draft && (
        <div className="st-block">
          <label htmlFor="st-draft" className="st-meta">Local draft · nothing is sent</label>
          <textarea id="st-draft" className="st-input" rows={4} value={draft.text} onChange={(e) => setDraft({ id: a.id, text: e.target.value })} placeholder="Write a reply. Copy it yourself when ready." />
          <button type="button" className="st-link-btn" onClick={() => void navigator.clipboard?.writeText(draft.text)}>Copy</button>
        </div>
      )}
    </section>
  );
}

export function Needs({ state }: { state: TodayState }) {
  const [more, setMore] = useState(false);
  const tz = state.timezone;
  const row = (a: ActionView) => (
    <li key={a.id}>
      <button type="button" className="st-needs-title" onClick={() => { focusRequest.pending = true; strideActions.select(a.id); }} aria-label={`Make primary: ${a.title}`}>
        {a.title} <span aria-hidden="true">↗</span>
      </button>
      <p className="st-needs-meta">
        {[a.kicker, a.suggestion, sourcesOf(a).join(" · ")].filter(Boolean).join(" · ")}
      </p>
    </li>
  );
  return (
    <section aria-labelledby="st-needs-h">
      <div className="st-section-head">
        <h2 id="st-needs-h" className="st-h2">Needs you</h2>
        <span className="st-meta">{state.remaining_count} more</span>
      </div>
      {state.secondary.length === 0 && (
        <p className="st-sub" style={{ padding: "12px 0" }}>{state.empty_text ?? "No other requests."}</p>
      )}
      <ul className="st-needs-list">
        {state.secondary.map(row)}
        {more && state.more.map(row)}
      </ul>
      {state.more_count > 0 && (
        <button type="button" className="st-link-btn" aria-expanded={more} onClick={() => setMore(!more)}>
          {more ? "Show fewer" : `Show ${state.more_count} more`}
        </button>
      )}
      {state.deferred.length > 0 && (
        <details>
          <summary>Deferred · {state.deferred.length}</summary>
          <ul className="st-list">
            {state.deferred.map((d) => (
              <li key={d.action_id} className="st-row" style={{ justifyContent: "space-between" }}>
                <span>
                  {d.title}
                  <br />
                  <span className="st-sub">Deferred until {d.wake_label ?? "brought back"}{d.wake_after_deadline ? " · after the deadline" : ""}</span>
                </span>
                <button type="button" className="st-link-btn" onClick={() => strideActions.bringBack(d.action_id)}>Bring back</button>
              </li>
            ))}
          </ul>
        </details>
      )}
      <Link href="/stride/inbox" className="st-triage">
        Inbox triage · {state.fyi.count} FYIs{state.needs_review_count > 0 ? ` · ${state.needs_review_count} to review` : ""}
      </Link>
      <span className="st-sr">{tz}</span>
    </section>
  );
}

export function Day({ state }: { state: TodayState }) {
  const tz = state.timezone;
  const ag = state.agenda;
  const titles = titleLookup(state);
  const seq = [...ag.current, ...ag.next_two.filter((m) => !ag.current.some((c) => c.occurrence_id === m.occurrence_id))];
  const first = ag.current.length ? ag.current[ag.current.length - 1] : ag.next_two[0];
  const lastOfBlock = ag.current.length
    ? ag.current[ag.current.length - 1]
    : ag.next_two[0] && ag.next_two[1]?.overlaps_with.includes(ag.next_two[0].occurrence_id) ? ag.next_two[1] : ag.next_two[0];
  const gapStart = ag.busy_until ?? (lastOfBlock ? lastOfBlock.end : null);
  const rows = seq.flatMap((m) => {
    const prep = m.prep_action_ids.map((id) => titles.get(id)).filter(Boolean);
    const out = [
      <li key={m.occurrence_id} className="st-day-row">
        <span className="st-mono">{clock(m.start, tz)}</span>
        <span>
          {m.title}{m.tentative ? " (tentative)" : ""}
          <span className="st-day-prep" style={{ display: "block" }}>
            {minutesBetween(m.start, m.end)} min{prep.length ? ` · Prep: ${prep.join(", ")}` : ""}
            {m.overlaps_with.length ? " · overlaps another meeting" : ""}
          </span>
        </span>
      </li>,
    ];
    if (first && m.occurrence_id === lastOfBlock?.occurrence_id && gapStart && ag.open_after_minutes !== null) {
      out.push(
        <li key={`gap-${m.occurrence_id}`} className="st-day-row st-day-rest">
          <span className="st-mono">{clock(gapStart, tz)}</span>
          <span>{ag.open_after_minutes} min open</span>
        </li>,
      );
    }
    return out;
  });
  return (
    <section aria-labelledby="st-day-h">
      <div className="st-section-head st-day-head"><h2 id="st-day-h" className="st-h2">Your day</h2></div>
      <ul>
        <li className="st-day-row st-day-now-row">
          <span className="st-mono" style={{ color: "var(--st-volt)" }}>Now</span>
          <span className="st-day-now">{ag.headline}</span>
        </li>
        {rows}
        {ag.free_time_suppressed && (
          <li className="st-day-row"><span className="st-mono">Note</span><span className="st-warn">Free time hidden: calendar is not current</span></li>
        )}
      </ul>
    </section>
  );
}

export function Promises({ state }: { state: TodayState }) {
  const [all, setAll] = useState(false);
  const p = state.promises;
  const shown = all ? p.confirmed : p.confirmed.slice(0, p.shown_limit);
  return (
    <section aria-labelledby="st-prom-h">
      <div className="st-section-head"><h2 id="st-prom-h" className="st-h2">My promises</h2></div>
      <ul>
        {shown.map((r) => (
          <li key={r.action_id} className="st-promise">
            <input id={`pr-${r.action_id}`} type="checkbox" className="st-check" checked={false} onChange={() => strideActions.toggleComplete(r.action_id)} />
            <label htmlFor={`pr-${r.action_id}`}>
              <span className="st-promise-title">{r.title}</span>
              <span className="st-sub" style={{ display: "block" }}>
                {[r.recipient, dueText(r.deadline)].filter(Boolean).join(" · ")}{r.is_primary ? " · Your promise (shown above)" : ""}
              </span>
            </label>
          </li>
        ))}
      </ul>
      {p.confirmed.length === 0 && <p className="st-sub" style={{ padding: "12px 0" }}>No open promises.</p>}
      {p.confirmed.length > p.shown_limit && (
        <button type="button" className="st-link-btn" onClick={() => setAll(!all)} aria-expanded={all}>
          {all ? "Show fewer" : `Show all ${p.confirmed.length}`}
        </button>
      )}
      {p.completed.length > 0 && (
        <details>
          <summary>Done · {p.completed.length}</summary>
          <ul>
            {p.completed.map((r) => (
              <li key={r.action_id} className="st-promise st-promise-done">
                <input id={`pd-${r.action_id}`} type="checkbox" className="st-check" checked readOnly={false} onChange={() => strideActions.toggleComplete(r.action_id)} />
                <label htmlFor={`pd-${r.action_id}`}><span className="st-promise-title">{r.title}</span></label>
              </li>
            ))}
          </ul>
        </details>
      )}
      {p.suggestions.length > 0 && (
        <details>
          <summary>{p.suggestions.length} possible promise{p.suggestions.length > 1 ? "s" : ""} · {[...new Set(p.suggestions.map((s) => s.source ?? "Local"))].join(", ")}</summary>
          <ul className="st-list">
            {p.suggestions.map((s) => (
              <li key={s.action_id}>
                <q>{s.supporting_words}</q>
                <p className="st-sub">{[s.recipient && `To ${s.recipient}`, s.deadline.label, s.ambiguity].filter(Boolean).join(" · ")}</p>
                <div className="st-row">
                  {["Confirm", "Edit", "Dismiss"].map((t) => <button key={t} type="button" className="st-ghost" disabled aria-describedby="st-review-note">{t}</button>)}
                </div>
              </li>
            ))}
          </ul>
          <p id="st-review-note" className="st-meta">Reviewing suggestions is not enabled in this preview.</p>
        </details>
      )}
    </section>
  );
}

function metricParts(m: Metric): { v: string; l: string } {
  if (m.state === "unavailable") return { v: "—", l: "Unavailable" };
  if (m.state === "unknown") return { v: "?", l: "Wait unknown" };
  switch (m.key) {
    case "tickets_done": return { v: `${m.value} / ${m.denominator}`, l: "Tickets done" };
    case "tickets_blocked": return { v: String(m.value), l: `Blocked${m.qualifier ? ` ${m.qualifier}` : ""}` };
    case "prs_in_review": return { v: String(m.value), l: m.value === 1 ? "PR in review" : "PRs in review" };
    case "oldest_review_wait": return m.state === "none" ? { v: "None", l: "waiting for a first review" } : { v: `${m.value}h`, l: "Oldest first review wait" };
  }
}

export function TeamFlow({ state }: { state: TodayState }) {
  const t = state.team;
  return (
    <section className="st-teamflow" aria-labelledby="st-team-h">
      <details>
        <summary>
          <h2 id="st-team-h" className="st-h2" style={{ fontSize: 16, fontStyle: "normal" }}>Team flow</h2>
          {t.sprint ? <span className="st-sprint">/ {t.sprint.name} · Day {t.sprint.day} of {t.sprint.total_days}</span> : <span className="st-sub">/ {t.empty_text}</span>}
        </summary>
        {t.sprint?.goal && <p className="st-sub">Sprint goal: {t.sprint.goal}</p>}
        <ul className="st-list">
          {t.metrics.map((m) => (
            <li key={m.key} className="st-sub">
              <Link className="st-link st-link-row" href={`/stride/delivery?measure=${m.key}`}>{metricParts(m).l}</Link>: {m.contributing_ids.join(", ") || "none"}
              {m.unmapped_ids.length ? ` · unmapped: ${m.unmapped_ids.join(", ")}` : ""}
            </li>
          ))}
        </ul>
      </details>
      <div className="st-metrics">
        {t.metrics.map((m) => {
          const { v, l } = metricParts(m);
          return (
            <Link key={m.key} href={`/stride/delivery?measure=${m.key}`} className="st-metric" aria-label={`${v} ${l}. Open filtered Delivery`}>
              <span className="st-metric-v">{v}</span>
              <span className="st-metric-l">{l}{m.stale ? " · stale" : ""}</span>
            </Link>
          );
        })}
      </div>
    </section>
  );
}
