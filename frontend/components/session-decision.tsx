"use client";

import "./session-decision.css";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { WorkoutPlan } from "@/lib/api";

/**
 * What the server says about a served plan, and the read-only decision views.
 * Nothing here recomputes DailyState or writes: every fetch is a GET, and the
 * only words that come from code are labels for server fields.
 */

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

async function get<T>(path: string): Promise<T | null> {
  const res = await fetch(`${BASE}${path}`, { cache: "no-store" });
  if (res.status === 404) return null;
  if (!res.ok) throw new Error(`${res.status} ${path.split("?")[0]}`);
  return res.json();
}

export type PlanStatus = "prior_date" | "provisional" | "executed" | "validated_today" | "sending" | "delivery_failed";

/** Fields the plan route serves beyond the typed WorkoutPlan; all optional until the server that sends them is deployed. */
export interface PlanMeta {
  plan_date?: string;
  plan_status?: PlanStatus;
  session_day?: string | null;
  revision?: number | null;
  delivery_status?: string | null;
  /** Set by the server when the last generation attempt failed; the plan above is then the retained prior revision. */
  generation?: { status: "ok" | "failed"; error?: string | null; failed_at?: string | null } | null;
}
export type ServedPlan = WorkoutPlan & PlanMeta;

/** The plan's own date, as the server stamped it. `generated_at` carries the plan date on every stored plan. */
export const planDate = (p: ServedPlan): string => p.plan_date ?? p.execution?.plan_date ?? p.generated_at;

const fmtDay = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });

/** Heading and description from explicit fields. `focus` is only stripped of the session name it starts with. */
export function planHeading(p: ServedPlan): { head: string; rest: string } {
  const focus = p.recommendation.focus ?? "";
  const day = p.session_day;
  if (!day) return { head: "Today's session", rest: focus };
  const rest = focus.startsWith(day) ? focus.slice(day.length).replace(/^\s*[:—-]\s*/, "") : focus;
  return { head: day, rest };
}

export interface Label {
  text: string;
  tone: "good" | "warn" | "bad" | "dim";
}

/** One explicit status label for a served plan; never inferred from dates in the browser. */
export function statusLabel(p: ServedPlan): Label {
  const d = fmtDay(planDate(p));
  switch (p.plan_status) {
    case "prior_date":
      return { text: `Prior plan · ${d} · history only`, tone: "warn" };
    case "provisional":
      return { text: `Provisional · ${d} · not validated for its own day`, tone: "warn" };
    case "executed":
      return { text: `Trained · ${d} · the record, not a target`, tone: "good" };
    case "sending":
      return { text: `Sending to Hevy · ${d}`, tone: "warn" };
    case "delivery_failed":
      return { text: `Hevy delivery failed · ${d}`, tone: "bad" };
    case "validated_today":
      return { text: `Validated today · ${d}`, tone: "good" };
    default:
      return { text: `Status not reported · ${d}`, tone: "dim" };
  }
}

interface HevyStatus {
  recent_routines: { date: string; routine_id: string; title: string; pushed_at: string }[];
}

/** Hevy routine the server recorded for this plan date, so "In Hevy" survives a reload and a second device. */
export function useHevyRecord(date: string) {
  const q = useQuery({ queryKey: ["hevy-status"], queryFn: () => get<HevyStatus>("/api/hevy/status"), staleTime: 30_000 });
  const routine = q.data?.recent_routines.find((r) => r.date === date) ?? null;
  return { routine, query: q };
}

export type SendKind = "ready" | "blocked" | "delivered" | "checking" | "failed" | "uncertain";
export interface SendState {
  kind: SendKind;
  button: string;
  note: string | null;
}

/** Whether the Send action is allowed, from server fields only. */
export function sendState(p: ServedPlan, record: { pushed_at: string } | null, local: "idle" | "pushing" | "uncertain" | "rechecked" | "ok", decisionStatus?: string): SendState {
  if (p.recommendation.intensity === "rest" || decisionStatus === "rest" || decisionStatus === "unavailable")
    return { kind: "blocked", button: decisionStatus === "unavailable" ? "Unavailable" : "Rest day", note: "No lift is sent on a rest or blocked day, and nothing here overrides that." };
  const delivered = p.delivery_status === "delivered" || record != null || local === "ok";
  if (p.plan_status === "executed") return { kind: "blocked", button: "Trained", note: "Already trained: sending would re-prescribe pre-session loads." };
  if (p.plan_status === "prior_date") return { kind: "blocked", button: "Prior plan", note: "This is a prior day's plan, shown as history. It cannot be sent." };
  if (p.plan_status === "provisional") return { kind: "blocked", button: "Provisional", note: "A future day's plan is provisional and cannot be sent yet." };
  if (!p.plan_status) return { kind: "blocked", button: "Send unavailable", note: "The server did not report this plan's status, so sending is off. Reload to re-read it." };
  if (local === "pushing" || p.plan_status === "sending") return { kind: "checking", button: "Checking Hevy…", note: "Delivery is in flight. Re-check reads the server record; it sends nothing." };
  if (delivered) return { kind: "delivered", button: "In Hevy ✓", note: null };
  if (local === "uncertain") return { kind: "uncertain", button: "Check Hevy", note: "The send did not return an answer, so it may or may not have reached Hevy. Check first; a second send could duplicate it." };
  if (p.plan_status === "delivery_failed") return { kind: "failed", button: "Send again", note: "The last delivery failed. Nothing reached Hevy." };
  return { kind: "ready", button: "Send to Hevy", note: null };
}

// ── Decision record ──────────────────────────────────────────────────────────

interface Fact { id: string; kind: string; key: string; value: unknown; unit?: string; as_of: string; rule?: string; modifiers?: string[] }
interface Decision {
  plan_date: string;
  phase: string;
  session_day: string | null;
  minutes_available: number;
  status: "eligible" | "rest" | "unavailable";
  facts: Fact[];
  reasons: { code: string; fact_ids: string[] }[];
  protected: string[];
  optional: string[];
  short_variant: { minutes: number; keeps: unknown[]; dropped: string[]; trimmed: unknown[] } | null;
  unknowns: string[];
  changes?: { label: string; was?: string | null; now?: string | null; reason?: string | null }[];
  answers: { what_would_change: string[] };
}
interface DecisionResp { revision: number; decision: Decision; first_screen: { text: string; source: string } }
interface Preview {
  proposal: boolean;
  read_only: boolean;
  schedule_status: string;
  unchanged: number;
  changed: { date: string; was: string | null; proposed: Decision; provisional: boolean; reasons: string[] }[];
}

export const useDecision = (date: string, revision?: number | null) =>
  useQuery({
    queryKey: ["decision", date, revision ?? "latest"],
    queryFn: () => get<DecisionResp>(`/api/training/decisions/${date}${revision ? `?revision=${revision}` : ""}`),
    staleTime: 60_000,
  });

const ruleWords = (c: string) => c.replace(/^(volume|select)_/, "").replace(/_/g, " ");
const factText = (f: Fact) =>
  `${f.key.replace(/_/g, " ")}: ${Array.isArray(f.value) ? f.value.join(", ") : String(f.value)}${f.unit ? ` ${f.unit}` : ""}` +
  (f.rule ? ` (${[f.rule, ...(f.modifiers ?? [])].map(ruleWords).join(", ")})` : "");

type Open = null | "why" | "changed" | "short" | "proposal";

function Toggle({ id, open, set, children }: { id: Exclude<Open, null>; open: Open; set: (o: Open) => void; children: string }) {
  const on = open === id;
  return (
    <button type="button" className="btn btn-ghost sd-toggle" aria-expanded={on} aria-controls={`sd-${id}`} onClick={() => set(on ? null : id)}>
      {children}
    </button>
  );
}

function Rev({ d, label }: { d: Decision; label: string }) {
  return (
    <div className="sd-rev">
      <span className="td-label">{label}</span>
      <b>{d.session_day ?? "No session"}</b>
      <span>
        {d.minutes_available} min · {d.status}
      </span>
      {d.protected.length > 0 && <span>Kept first: {d.protected.join(", ")}</span>}
    </div>
  );
}

/** Why today, what changed, a shorter-plan preview and the read-only proposal. All GETs. */
export function SessionDecision({ p }: { p: ServedPlan }) {
  const date = planDate(p);
  const [open, setOpen] = useState<Open>(null);
  const [viewOld, setViewOld] = useState(false);
  const cur = useDecision(date, p.revision);
  const rev = cur.data?.revision ?? null;
  const prev = useDecision(date, rev && rev > 1 ? rev - 1 : null);
  const prevData = rev && rev > 1 ? prev.data : null;
  const prop = useQuery({ queryKey: ["training-preview", date], queryFn: () => get<Preview>(`/api/training/preview?date=${date}`), staleTime: 60_000, enabled: open === "proposal" });

  if (cur.isError) return <p className="td-note bad">Why today is unavailable: the decision record did not load. The workout above is unaffected.</p>;
  if (cur.isPending) return null;
  if (!cur.data) return <p className="sd-none">No stored decision record for this plan, so there is no stored reason to show.</p>;
  const { decision: d, first_screen: fs } = cur.data;
  const changes = d.changes ?? [];
  const showChanged = prevData != null && (changes.length > 0 || prevData.decision.session_day !== d.session_day || prevData.decision.minutes_available !== d.minutes_available);
  const sv = d.short_variant;

  return (
    <div className="sd">
      <div className="sd-bar" role="group" aria-label="Decision details">
        <Toggle id="why" open={open} set={setOpen}>Why today?</Toggle>
        {showChanged && <Toggle id="changed" open={open} set={setOpen}>What changed?</Toggle>}
        {sv && <Toggle id="short" open={open} set={setOpen}>I have less time</Toggle>}
        <Toggle id="proposal" open={open} set={setOpen}>Week proposal</Toggle>
      </div>

      {open === "why" && (
        <div id="sd-why" className="sd-panel">
          <p>{fs.text}</p>
          {d.facts.length > 0 && (
            <ul className="sd-facts">
              {d.facts.map((f) => (
                <li key={f.id}>
                  {factText(f)} <span className="sd-dim">as of {f.as_of}</span>
                </li>
              ))}
            </ul>
          )}
          {d.unknowns.length > 0 && <p className="sd-dim">Not known: {d.unknowns.map((u) => u.replace(/_/g, " ")).join(", ")}.</p>}
          {d.answers.what_would_change.length > 0 && <p className="sd-dim">This changes if {d.answers.what_would_change.join(", or ")}.</p>}
        </div>
      )}

      {open === "changed" && prevData && (
        <div id="sd-changed" className="sd-panel">
          <div className="sd-cmp">
            <Rev d={prevData.decision} label={`Revision ${prevData.revision} · read-only`} />
            <Rev d={d} label={`Revision ${rev} · current`} />
          </div>
          {changes.length > 0 ? (
            <ul className="sd-facts">
              {changes.map((c, i) => (
                <li key={i}>
                  {c.label}
                  {c.was != null || c.now != null ? `: ${c.was ?? "none"} → ${c.now ?? "none"}` : ""}
                  {c.reason ? ` · ${c.reason}` : ""}
                </li>
              ))}
            </ul>
          ) : (
            <p className="sd-dim">The server stored no reason for this change.</p>
          )}
          <button type="button" className="btn btn-ghost sd-toggle" onClick={() => setViewOld((v) => !v)} aria-expanded={viewOld}>
            {viewOld ? "Hide" : "View"} revision {prevData.revision}
          </button>
          {viewOld && (
            <div className="sd-old" role="region" aria-label={`Revision ${prevData.revision}, read only`}>
              <span className="td-label">Old revision · history only · not sendable</span>
              <p>{prevData.first_screen.text}</p>
            </div>
          )}
        </div>
      )}

      {open === "short" && sv && (
        <div id="sd-short" className="sd-panel">
          <p>
            <b>{sv.minutes}-minute version</b> · server-validated · a preview only, nothing is changed or sent.
          </p>
          <p>Stays: {d.protected.length ? d.protected.join(", ") : "the session's main lifts"}.</p>
          <p>Drops: {sv.dropped.length ? sv.dropped.join(", ") : "nothing, sets are trimmed instead"}.</p>
          <p className="sd-dim">Choosing this version needs a server route that does not exist yet, so the current plan stays as is.</p>
        </div>
      )}

      {open === "proposal" && (
        <div id="sd-proposal" className="sd-panel">
          <span className="td-label">Proposal · not saved · no exercises</span>
          {prop.isPending && <p className="sd-dim">Reading the proposal…</p>}
          {prop.isError && <p className="td-note bad">The proposal did not load.</p>}
          {prop.data === null && <p className="sd-dim">The server has no proposal route.</p>}
          {prop.data && prop.data.changed.length === 0 && <p>No day differs from what is accepted ({prop.data.unchanged} match).</p>}
          {prop.data && prop.data.changed.length > 0 && (
            <ul className="sd-facts">
              {prop.data.changed.map((c) => (
                <li key={c.date}>
                  {fmtDay(c.date)}: {c.was ?? "no accepted plan"} → {c.proposed.session_day ?? "none"}, {c.proposed.minutes_available} min{c.provisional ? " · provisional" : ""}
                  {c.reasons.length ? ` · ${c.reasons.join("; ")}` : ""}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

/** Rest or blocked: the reason from the server, and the fact that nothing can be sent. */
export function RestNotice({ p }: { p: ServedPlan }) {
  const decisionStatus = useDecision(planDate(p), p.revision).data?.decision.status;
  if (p.recommendation.intensity !== "rest" && decisionStatus !== "rest" && decisionStatus !== "unavailable") return null;
  const why = p.recommendation.summary ?? p.readiness_summary ?? "The server marked this day as rest.";
  return (
    <div className="sd-notice rest" role="note">
      <b>{decisionStatus === "unavailable" ? "Blocked · no session" : "Rest day · nothing to send"}</b>
      <p>{why}</p>
      {p.cooldown && <p className="sd-dim">Written with the plan: {p.cooldown}</p>}
    </div>
  );
}

/** Generation failed: the plan on screen is the retained prior revision, with its own eligibility. Retry is generation only, never delivery. */
export function GenerationNotice({ p, localError, busy, onRetry }: { p: ServedPlan; localError: string | null; busy: boolean; onRetry: () => void }) {
  const failed = p.generation?.status === "failed" || localError != null;
  if (!failed) return null;
  const err = localError ?? p.generation?.error ?? null;
  const send = sendState(p, null, "idle");
  return (
    <div className="sd-notice gen" role="alert">
      <b>Plan generation failed</b>
      <p>
        {err ? `${err}. ` : ""}Showing the retained {p.revision ? `revision ${p.revision}` : "prior plan"} for {fmtDay(planDate(p))}, which is {send.kind === "blocked" ? `not sendable (${send.button.toLowerCase()})` : send.kind === "delivered" ? "already in Hevy" : "still the accepted plan"}. Delivery is unaffected.
      </p>
      <button type="button" className="btn btn-secondary" onClick={onRetry} disabled={busy}>{busy ? "Retrying…" : "Retry generation"}</button>
    </div>
  );
}
