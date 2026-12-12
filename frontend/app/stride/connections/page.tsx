"use client";

import { clock } from "../_components/format";
import { SCENARIOS } from "@/lib/stride-api";
import { strideActions } from "../_components/store";
import { useToday } from "../_components/use-today";

const NAMES: Record<string, string> = { jira: "Jira", github: "GitHub", slack: "Slack", "outlook-mail": "Outlook mail", "outlook-calendar": "Outlook calendar" };

export default function ConnectionsPage() {
  const { state, meta, q, local } = useToday();
  if (q.isError) return <p className="st-err" role="alert">Could not load the sample data.</p>;
  if (!state) return <p className="k-panel-q" role="status">Loading sample data…</p>;
  return (
    <>
      <div className="st-titlerow"><h1 className="k-question">Connections</h1></div>
      <p className="k-panel-q">{meta?.label}. No provider is connected; every row below is part of the sample.</p>
      <p className="k-eyebrow">A green status describes this sample only. It never means all company data is included.</p>
      <div className="st-block">
        <label htmlFor="st-scenario" className="k-eyebrow">Simulate a failure (sample only)</label>{" "}
        <select
          id="st-scenario"
          className="st-input st-select"
          value={local?.scenario ?? ""}
          onChange={(e) => void strideActions.setScenario(e.target.value || null)}
        >
          <option value="">None · normal sample</option>
          {Object.entries(SCENARIOS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
        </select>
      </div>
      <ul className="st-list st-block">
        {state.sources.rows.map((r) => (
          <li key={`${r.source}:${r.account}`}>
            <p><strong>{NAMES[r.source] ?? r.source}</strong> <span className={r.status === "fresh" ? "k-eyebrow volt" : "st-warn"}>{r.status}</span></p>
            <p className="k-panel-q">
              Last complete read: {r.last_complete_success ? clock(r.last_complete_success, state.timezone) : "never"} · Last attempt: {r.last_attempt ? clock(r.last_attempt, state.timezone) : "never"}
            </p>
            {r.warning && <p className="st-warn">{r.warning}</p>}
            <div className="st-row">
              {["Connect", "Retry", "Disconnect"].map((t) => <button key={t} type="button" className="st-ghost" disabled aria-describedby="c-why">{t}</button>)}
            </div>
          </li>
        ))}
      </ul>
      <p id="c-why" className="k-eyebrow">Disabled: the demo never contacts a provider.</p>
    </>
  );
}
