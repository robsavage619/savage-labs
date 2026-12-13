"use client";

import "./weekly-review.css";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";

// Types and fetch live here until wiring moves them into lib/api.ts (docs/audits/pc-p5-wiring.md).
export interface WeeklyReview {
  as_of: string; status: string; reasons: string[];
  counts: { eligible: number; excluded_by_reason: Record<string, number> };
  data: {
    sentences: { performance: string; body_composition: string; conditioning: string };
    adjustment: { kind: "continue" | "review" | "ask_coach"; text: string; evidence: string[] };
    data_gaps: string[];
    prompt: { subject_key: string; text: string } | null;
    claims: string;
  };
}

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
async function load(): Promise<WeeklyReview> {
  const res = await fetch(`${BASE}/api/training/weekly-review`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} /api/training/weekly-review`);
  return res.json();
}

const READINGS = [
  ["performance", "Performance", "Delivered prescriptions that have a matched Hevy session, last 4 weeks"],
  ["body_composition", "Body composition", "Weight and waist evidence from the cut review"],
  ["conditioning", "Conditioning", "Structured aerobic minutes; court time is reported separately"],
] as const;

export function WeeklyReview() {
  const q = useQuery({ queryKey: ["weekly-review"], queryFn: load, staleTime: 5 * 60 * 1000 });
  if (q.error && !q.data) {
    return (
      <section className="wr" id="weekly-review" aria-labelledby="wr-h">
        <p className="wr-err" role="alert">
          Couldn&apos;t load the weekly review: {String(q.error)}{" "}
          <button className="btn btn-ghost" onClick={() => q.refetch()}>Retry</button>
        </p>
      </section>
    );
  }
  if (!q.data) return <section className="wr" id="weekly-review" aria-busy="true"><div className="wr-skel" /></section>;
  const d = q.data.data;
  return (
    <section className="wr" id="weekly-review" aria-labelledby="wr-h">
      <header className="wr-head">
        <span className="wr-label">Training · week in review</span>
        <h3 id="wr-h">Weekly review</h3>
        <p>Three separate readings and at most one proposed change. They are never combined into a score.</p>
      </header>
      <dl className="wr-list">
        {READINGS.map(([key, title, hint]) => (
          <div className="wr-row" key={key}>
            <dt><b>{title}</b><span>{hint}</span></dt>
            <dd>{d.sentences[key]}</dd>
          </div>
        ))}
      </dl>
      <div className={`wr-adjust wr-${d.adjustment.kind}`} role="note">
        <b>{d.adjustment.kind === "continue" ? "Proposed adjustment" : d.adjustment.kind === "review" ? "Review before changing anything" : "Worth a coach question"}</b>
        <p>{d.adjustment.text}</p>
        {d.adjustment.kind === "ask_coach" && <Link className="wr-link" href="/lab#coach-questions">Open coach questions in the Lab</Link>}
        {d.adjustment.evidence.length > 0 && <ul>{d.adjustment.evidence.map((e) => <li key={e}>{e}</li>)}</ul>}
      </div>
      {d.data_gaps.length > 0 && (
        <div className="wr-gaps">
          <b>What is missing</b>
          <ul>{d.data_gaps.map((g) => <li key={g}>{g}</li>)}</ul>
        </div>
      )}
      {d.prompt && <p className="wr-ask">{d.prompt.text}</p>}
      {q.data.status === "insufficient" && <p className="wr-note">{q.data.reasons.join(" ")} Counts shown are descriptive only.</p>}
    </section>
  );
}
