"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getDraft } from "./routines-run";

const AUDIENCES: [string, string][] = [
  ["standup", "Standup"],
  ["one_on_one", "Private 1:1"],
  ["product_partner", "Product partner"],
  ["personal_planning", "Personal planning"],
  ["leadership", "Leadership update"],
];

/** Audience drafts. Switching audience rebuilds the preview; edits stay under their own audience. */
export function RoutinesDrafts({ person = "Jo" }: { person?: string }) {
  const [audience, setAudience] = useState("standup");
  const [edits, setEdits] = useState<Record<string, string>>({});
  const q = useQuery({ queryKey: ["stride", "draft", audience, person], queryFn: () => getDraft(audience, audience === "one_on_one" ? person : undefined), retry: false });
  const text = edits[audience] ?? q.data?.text ?? "";
  return (
    <section aria-label="Drafts by audience">
      <h2 className="k-panel-title">Draft for</h2>
      <label>
        <span className="st-sr">Audience</span>
        <select value={audience} onChange={(e) => setAudience(e.target.value)} style={{ minHeight: 44 }}>
          {AUDIENCES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      </label>
      <div aria-live="polite">
        {q.isPending && <p>Building preview…</p>}
        {q.isError && (
          <p role="alert">
            Could not build the draft: {q.error.message}{" "}
            <button type="button" className="st-link-btn" onClick={() => void q.refetch()}>Retry</button>
          </p>
        )}
      </div>
      {q.data && (
        <>
          <label>
            <span className="k-eyebrow">{q.data.label} draft · local preview only · sample</span>
            <textarea value={text} onChange={(e) => setEdits({ ...edits, [audience]: e.target.value })} rows={8} style={{ width: "100%" }} />
          </label>
          {edits[audience] !== undefined && (
            <button type="button" className="st-link-btn" onClick={() => setEdits(Object.fromEntries(Object.entries(edits).filter(([k]) => k !== audience)))}>
              Rebuild from allowed facts
            </button>
          )}
          <p className="k-panel-q">Sources: {q.data.sources.length ? q.data.sources.join(", ") : "none for this audience"}. Opening, copying or editing never closes an item.</p>
        </>
      )}
    </section>
  );
}
