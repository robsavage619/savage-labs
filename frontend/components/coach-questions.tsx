"use client";

import "./coach-questions.css";
import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

// Types and fetch live here until wiring moves them into lib/api.ts (docs/audits/pc-coachq-wiring.md).
interface Proposal { id: string; current: unknown; proposed: unknown; scope: string; reason: string; expires_at: string; state: string; version: number }
interface Question {
  id: string; owner: string; question: string; state: string; version: number; source_revision: string | null;
  created_at: string; updated_at: string; next_review_at: string | null; expires_at: string | null;
  answer_kind: string | null; missing_inputs: string[]; proposal: Proposal | null;
  answer_refs: null | { verified?: { resolved: number; span: { from: string; to: string } | null }; reported?: { eligible_n: number | null }; unverified_text?: { limitations: string[] }; allowable_action?: string };
  candidate_actions: { key: string; label: string }[];
}

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";
const KEY = process.env.NEXT_PUBLIC_SHC_KEY ?? "";

const GROUPS: { key: string; label: string; states: string[] }[] = [
  { key: "queued", label: "Queued", states: ["queued"] },
  { key: "investigating", label: "Investigating", states: ["assigned"] },
  { key: "input", label: "Needs your input", states: ["needs_data"] },
  { key: "inconclusive", label: "Inconclusive", states: ["inconclusive", "blocked"] },
  { key: "review", label: "Ready for review", states: ["answered", "proposed_change"] },
  { key: "closed", label: "Closed", states: ["applied_to_explanation", "approved", "declined", "closed", "expired", "superseded"] },
];
const STATE_LABEL: Record<string, string> = {
  blocked: "Blocked", answered: "Answered", proposed_change: "Change proposed", applied_to_explanation: "Applied to explanation",
  approved: "Approved", declined: "Declined", closed: "Closed", expired: "Expired", superseded: "Superseded",
};
const md = (iso: string) => new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const show = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v));

async function load(): Promise<{ questions: Question[]; count: number }> {
  const res = await fetch(`${BASE}/api/research/coach-questions`, { cache: "no-store" });
  if (!res.ok) throw new Error(`${res.status} /api/research/coach-questions`);
  return res.json();
}

function Item({ q, onDecided }: { q: Question; onDecided: () => void }) {
  const [busy, setBusy] = useState(false);
  const [later, setLater] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const a = q.answer_refs;
  const p = q.proposal;
  const [loadedAt] = useState(() => Date.now());
  const expired = !!p && new Date(p.expires_at).getTime() < loadedAt;
  const decide = async (decision: "approve" | "decline") => {
    if (!p) return;
    setBusy(true);
    setErr(null);
    try {
      const res = await fetch(`${BASE}/api/training/proposals/${p.id}/decision`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(KEY ? { "X-SHC-Key": KEY } : {}) },
        body: JSON.stringify({ decision, expected_version: p.version }),
      });
      if (!res.ok) {
        const e = await res.json().catch(() => ({}));
        setErr(typeof e.detail === "string" ? e.detail : e.detail?.message ?? `Failed (${res.status})`);
        if (res.status === 409) onDecided();
        return;
      }
      onDecided();
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <li className="cq-item">
      <p className="cq-q">{q.question}</p>
      <div className="cq-meta">
        <span className="cq-tag">{q.owner}</span>
        {STATE_LABEL[q.state] && <span>{STATE_LABEL[q.state]}</span>}
        <span>asked {md(q.created_at)}</span>
        {a?.verified?.span && <span>evidence {md(a.verified.span.from)}{a.verified.span.from !== a.verified.span.to ? ` to ${md(a.verified.span.to)}` : ""}</span>}
        {a?.reported?.eligible_n != null && <span>n = {a.reported.eligible_n} (reported)</span>}
        {q.next_review_at && <span>review {md(q.next_review_at)}</span>}
        {q.expires_at && !["closed", "approved", "declined", "applied_to_explanation", "expired", "superseded"].includes(q.state) && <span>expires {md(q.expires_at)}</span>}
        {q.source_revision && <span>from plan revision {q.source_revision} · <Link href="/training">Training</Link></span>}
      </div>
      {q.state === "needs_data" && q.missing_inputs.length > 0 && <p className="cq-ans">Needs: {q.missing_inputs.join("; ")}.</p>}
      {q.state === "blocked" && q.missing_inputs.length > 0 && <p className="cq-warn">Blocked: {q.missing_inputs.join("; ")}.</p>}
      {a && q.answer_kind && (
        <p className="cq-ans">
          {q.answer_kind.replace("_", " ")} answer{a.verified ? `, ${a.verified.resolved} source${a.verified.resolved === 1 ? "" : "s"} verified` : ""}
          {a.allowable_action && a.allowable_action !== "none" ? `. Effect: ${q.candidate_actions.find((c) => c.key === a.allowable_action)?.label ?? a.allowable_action}` : ". No change to coaching"}.
          {a.unverified_text?.limitations?.length ? ` Limits (unverified): ${a.unverified_text.limitations.join("; ")}.` : ""}
        </p>
      )}
      {p && p.state === "pending" && !later && (
        <>
          <div className="cq-cmp">
            <div><b>Current</b>{show(p.current)}</div>
            <div><b>Proposed</b>{show(p.proposed)}</div>
          </div>
          <p className="cq-ans">
            {p.reason}. Affects: {p.scope}.{" "}<Link href="/training">See the sessions on Training</Link>.{" "}
            {expired ? `Expired ${md(p.expires_at)}; it can no longer be accepted.` : `Expires ${md(p.expires_at)}.`}
          </p>
          <div className="cq-act" role="group" aria-label="Decide on this proposed change">
            <button className="btn btn-ghost" type="button" disabled={busy || expired} onClick={() => decide("approve")}>Accept</button>
            <button className="btn btn-ghost" type="button" disabled={busy || expired} onClick={() => decide("decline")}>Decline</button>
            <button className="btn btn-ghost" type="button" disabled={busy} onClick={() => setLater(true)}>Later</button>
          </div>
        </>
      )}
      {p && p.state === "pending" && later && <p className="cq-ans">Left for later; it stays pending until it expires. <button className="btn btn-ghost" type="button" onClick={() => setLater(false)}>Decide now</button></p>}
      {err && <p className="cq-warn" role="alert">{err}</p>}
    </li>
  );
}

function Wrap({ children }: { children: React.ReactNode }) {
  return <div className="cq" id="coach-questions">{children}</div>;
}

export function CoachQuestions() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["coach-questions"], queryFn: load, staleTime: 60_000 });
  if (q.error && !q.data) {
    return (
      <Wrap>
        <p className="ts-error" role="alert">Couldn&apos;t load coach questions: {String(q.error)} <button className="btn btn-ghost" onClick={() => q.refetch()}>Retry</button></p>
      </Wrap>
    );
  }
  if (!q.data) return <Wrap><div className="ts-skeleton" role="status" aria-label="Loading coach questions" style={{ height: 120 }} /></Wrap>;
  const refresh = () => qc.invalidateQueries({ queryKey: ["coach-questions"] });
  return (
    <Wrap>
      <p className="cq-lede">
        Questions the coach has asked a specialist, in the order they stand. Nothing here changes your training until you accept it.
      </p>
      {q.data.count === 0 && <p className="cq-lede">No coach questions yet.</p>}
      {GROUPS.map((g) => {
        const items = q.data.questions.filter((x) => g.states.includes(x.state));
        if (items.length === 0 && q.data.count > 0 && g.key !== "queued") return null;
        const body = (
          <ul className="cq-list">
            {items.map((x) => <Item key={x.id} q={x} onDecided={refresh} />)}
          </ul>
        );
        return (
          <section key={g.key} className={`cq-group cq-g-${g.key}`} aria-label={g.label}>
            <div className="cq-gh"><b>{items.length}</b>{g.label}</div>
            {g.key === "closed" && items.length > 0 ? <details className="cq-more"><summary>Show closed</summary>{body}</details> : items.length > 0 ? body : <p className="cq-lede">None right now.</p>}
          </section>
        );
      })}
    </Wrap>
  );
}
