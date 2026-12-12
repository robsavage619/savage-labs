// STRIDE demo data access. Read-only: every response is the labeled offline sample, never live.
import { keepPreviousData, useQuery } from "@tanstack/react-query";

const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export interface Deadline {
  kind: "instant" | "date" | "none";
  instant: string | null;
  on_date: string | null;
  label: string | null;
  overdue: boolean;
  minutes_remaining: number | null;
  time_risk: boolean;
  conflict: { evidence_id: string | null; at: string }[];
}
export interface Claim {
  evidence_id: string;
  source: string;
  actor: string | null;
  at: string | null;
  observed_only: boolean;
  excerpt: string | null;
  deep_link: string | null;
  stale: boolean;
  hidden: boolean;
}
export interface ActionView {
  id: string;
  kind: "decision" | "request" | "pr_review" | "follow_up" | "promise" | "capture";
  kicker: string;
  title: string;
  impact: string | null;
  suggestion: string | null;
  affected_person: string | null;
  deadline: Deadline;
  band: number | null;
  is_promise: boolean;
  blocker_count: number | null;
  pr_ref: string | null;
  pr_label: string | null;
  wait_hours: number | null;
  prep_meeting_ids: string[];
  source_changed: string | null;
  why: { rank_reason: string; claims: Claim[]; stale: boolean };
}
export interface PromiseRow {
  action_id: string;
  recipient: string | null;
  title: string;
  deadline: Deadline;
  follow_up_date: string | null;
  is_primary: boolean;
  supporting_words: string | null;
  origin: string;
  completed_at: string | null;
}
export interface SuggestionRow {
  action_id: string;
  recipient: string | null;
  title: string;
  supporting_words: string | null;
  deadline: Deadline;
  ambiguity: string | null;
  source: string | null;
  evidence_id: string | null;
  evidence_revision: number | null;
}
export interface AgendaMeeting {
  occurrence_id: string;
  title: string;
  start: string;
  end: string;
  minutes_until: number | null;
  tentative: boolean;
  private: boolean;
  prep_action_ids: string[];
  overlaps_with: string[];
}
export interface Agenda {
  state: "in_meeting" | "before_meeting" | "no_more_meetings" | "unavailable";
  headline: string;
  minutes_until_next: number | null;
  current: AgendaMeeting[];
  next_two: AgendaMeeting[];
  busy_until: string | null;
  open_after_minutes: number | null;
  stale: boolean;
  free_time_suppressed: boolean;
  all_day: string[];
  conflicts: [string, string][];
}
export interface Metric {
  key: "tickets_done" | "tickets_blocked" | "prs_in_review" | "oldest_review_wait";
  value: number | null;
  denominator: number | null;
  state: "known" | "none" | "unknown" | "unavailable";
  text: string;
  contributing_ids: string[];
  qualifier: string | null;
  unmapped_ids: string[];
  stale: boolean;
}
export interface SinceChange { heading: string; text: string; entity_ids: string[] }
export interface SourceRow {
  source: string;
  account: string | null;
  status: "fresh" | "stale" | "partial" | "error" | "revoked" | "unconfigured" | "unavailable";
  last_complete_success: string | null;
  last_attempt: string | null;
  minutes_since_success: number | null;
  warning: string | null;
}
export interface DeferredRow {
  action_id: string;
  title: string;
  wake_time: string | null;
  wake_label: string | null;
  waiting_on: string | null;
  wake_after_deadline: boolean;
}
export interface TodayState {
  as_of: string;
  timezone: string;
  local_date: string;
  revision: string;
  team_name: string;
  primary: ActionView | null;
  secondary: ActionView[];
  more: ActionView[];
  remaining_count: number;
  more_count: number;
  switch_offer: { action_id: string; text: string } | null;
  woken: string[];
  empty_state: "open" | "clear" | "unverified";
  empty_text: string | null;
  agenda: Agenda;
  promises: { shown_limit: number; confirmed: PromiseRow[]; completed: PromiseRow[]; suggestions: SuggestionRow[] };
  deferred: DeferredRow[];
  fyi: { count: number; groups: { label: string; count: number }[]; evidence_ids: string[] };
  needs_review_count: number;
  team: {
    sprint: { name: string; day: number; total_days: number; goal: string | null } | null;
    empty_text: string | null;
    metrics: Metric[];
    strip: string[];
    pull_requests: { ref: string; issue_key: string | null; label: string; wait_hours: number | null; on_today: boolean; reason: string }[];
    stale: boolean;
  };
  sources: { rows: SourceRow[]; all_current: boolean; line: string };
  since: {
    state: "none" | "first_run" | "valid" | "scope_changed" | "incomplete";
    label: string;
    count: number;
    resume_note: string | null;
    preview: SinceChange[];
    need_decision: SinceChange[];
    moved_forward: SinceChange[];
    still_waiting: { entity_id: string; text: string }[];
    coverage_warnings: string[];
    displayed_revisions: Record<string, string>;
  };
  selected_id: string | null;
}
export interface DeliveryIssue {
  key: string; project: string; title: string; status: string; owner: string | null;
  blocked_reason_key: string | null; pr_refs: string[];
}
export interface DeliveryPr {
  ref: string; number: number; issue_key: string | null; title: string; author: string | null;
  state: string; label: string; wait_hours: number | null; reviewers: string[]; reviewed: boolean;
  on_today: boolean; reason: string;
}
export interface Delivery {
  sprint: TodayState["team"]["sprint"];
  scope_note: string;
  issues: DeliveryIssue[];
  prs: DeliveryPr[];
  unlinked_pr_refs: string[];
  projects: string[];
  owners: string[];
  reviewers: string[];
}
export interface SampleMeta { mode: "sample"; label: string; clock: "frozen" }

/** The server's record of local work. Revisions are what a write must echo back. */
export interface LocalSnapshot {
  revision: number;
  revisions: { actions: Record<string, number>; promises: Record<string, number>; drafts: Record<string, number>; view: number };
  drafts: Record<string, string>;
  view: { selected_id: string | null; focus: boolean; resume_note: string | null; open_draft_for: string | null };
  undo: { id: string; label: string } | null;
  scenario: string | null;
  dismissals: Record<string, { reason: string | null }>;
  captures: { id: string; text: string; revision: number }[];
}
export interface Banner {
  kind: "source" | "calendar" | "review";
  source?: string;
  status?: string;
  text: string;
  action?: { label: string; enabled: boolean; why: string };
}
export interface Recovery {
  scenario: string | null;
  scenario_label: string | null;
  ai: { available: boolean; label: string };
  banners: Banner[];
  clear_claim_allowed: boolean;
  free_time_claim_allowed: boolean;
}
export const SCENARIOS: Record<string, string> = {
  stale_calendar: "Calendar last read at 8:00 AM",
  slack_revoked: "Slack access revoked",
  jira_partial: "Jira read was partial",
  all_failed: "Every source failed to refresh",
  resume_1002: "Laptop woke at 10:02 AM",
};
export interface StateResponse extends SampleMeta {
  state: TodayState;
  local: LocalSnapshot;
  recovery: Recovery;
}
export interface WriteResponse extends StateResponse {
  replayed: boolean;
  notice: string | null;
  record_id?: string;
}

/** A failed write. ``attempted`` is what the user was saving, so the UI can keep it. */
export class StrideWriteError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status: number,
    readonly attempted: Record<string, unknown> | null,
  ) {
    super(message);
  }
}

let token: Promise<string> | null = null;

async function sessionToken(fresh: boolean): Promise<string> {
  if (!token || fresh) {
    token = fetch(`${BASE}/api/stride/session`, { cache: "no-store" }).then(async (r) => {
      if (!r.ok) throw new StrideWriteError("The local service refused this page.", "no_session", r.status, null);
      return ((await r.json()) as { token: string }).token;
    });
    token.catch(() => { token = null; });
  }
  return token;
}

/** Load the stored page state. A 503 carries a plain-words reason (for example unreadable storage). */
export async function getState(): Promise<StateResponse> {
  let res: Response;
  try {
    res = await fetch(`${BASE}/api/stride/state`, { cache: "no-store" });
  } catch {
    throw new StrideWriteError("Could not reach the local service.", "unreachable", 0, null);
  }
  if (!res.ok) {
    const d = ((await res.json().catch(() => ({}))) as { detail?: { message?: string; code?: string } }).detail;
    throw new StrideWriteError(d?.message ?? `The local service answered ${res.status}.`, d?.code ?? "failed", res.status, null);
  }
  return (await res.json()) as StateResponse;
}

/** Send one local write with the session token. Throws ``StrideWriteError`` with the attempted values. */
export async function strideWrite(method: "POST" | "PATCH" | "PUT", path: string, body: unknown): Promise<WriteResponse> {
  const attempted = body as Record<string, unknown>;
  for (const fresh of [false, true]) {
    let res: Response;
    try {
      res = await fetch(`${BASE}/api/stride/${path}`, {
        method,
        cache: "no-store",
        headers: { "Content-Type": "application/json", "X-Stride-Session": await sessionToken(fresh) },
        body: JSON.stringify(body),
      });
    } catch {
      throw new StrideWriteError("Could not reach the local service. Nothing was saved.", "unreachable", 0, attempted);
    }
    if (res.status === 401 && !fresh) continue;
    if (res.ok) return (await res.json()) as WriteResponse;
    const detail = ((await res.json().catch(() => ({}))) as { detail?: unknown }).detail;
    const d = typeof detail === "object" && detail ? (detail as Record<string, unknown>) : {};
    throw new StrideWriteError(
      String(d.message ?? "The local write failed. Nothing was saved."),
      String(d.code ?? "failed"),
      res.status,
      (d.attempted as Record<string, unknown> | undefined) ?? attempted,
    );
  }
  throw new StrideWriteError("The local service refused this page.", "no_session", 401, attempted);
}

/** Delivery view with the stored local work applied. ``revision`` re-queries after each local write. */
export function useStrideDelivery(revision: number) {
  return useQuery({
    queryKey: ["stride", "delivery", revision],
    queryFn: async () => {
      const res = await fetch(`${BASE}/api/stride/local-delivery`, { cache: "no-store" });
      if (!res.ok) throw new Error(`STRIDE sample request failed (${res.status})`);
      return (await res.json()) as SampleMeta & { delivery: Delivery };
    },
    placeholderData: keepPreviousData,
    staleTime: Infinity,
  });
}
