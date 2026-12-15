// Pure helpers for "Where the plan changes": shapes the read-only preview and the schedule
// into one row per changed day. Nothing here fetches, writes or invents a workout.

export interface PreviewFact { id: string; key: string; value: unknown; source?: string; unit?: string | null }
export interface PreviewRecord {
  session_day: string | null; minutes_available: number; status: string;
  reasons: { code: string; fact_ids: string[] }[]; facts: PreviewFact[]; unknowns: string[];
}
export interface PreviewChange {
  date: string; was: string | null; proposed: PreviewRecord; reasons: string[]; provisional: boolean;
}
export interface Preview {
  proposal: boolean; shadow: boolean; read_only: boolean; schedule_status: string;
  changed: PreviewChange[]; unchanged: number;
}
export interface AvailabilityDay {
  date: string; weekday: string; is_today: boolean; gym_minutes: number | null; court_minutes: number | null;
  court_priority: string | null; locked: boolean;
}

export interface PlanChangeRow {
  date: string;
  weekday: string;
  current: string;
  hasCurrent: boolean;
  proposed: string;
  kind: "new" | "swap";
  window: string;
  why: string[];
  uncertainty: string[];
  label: "Proposal · not saved";
}

const REASON: Record<string, string> = {
  protect_court_slot: "A fixed court commitment is next, so lower-body work next to it is a tradeoff the schedule weighs.",
  hold_benchmark: "The benchmark lift stays first so it can be compared with last time.",
  gate_limit: "The recovery gate caps the intensity.",
  time_window: "The time window is short, so the session is sized to fit.",
  trial_protocol: "An active study needs its lift kept in place.",
  cut_priority_retention: "In a Performance Cut the aim is holding strength and conditioning.",
  weekly_volume_owed: "This week still owes work to some muscle regions.",
};
const UNKNOWN: Record<string, string> = {
  gym_time: "gym time not entered, a default budget is used",
  engine_rules: "the weekly volume and menu rule names could not be read",
  evidence_unverified: "the evidence behind a rule used here has not been reviewed, so the plain default applies",
  evidence_withdrawn: "the only evidence behind a rule used here was withdrawn, so the plain default applies",
};
const SOURCE: Record<string, string> = {
  confirmed_availability: "from the gym time you entered",
  default_budget: "default budget, no gym time entered",
};

export const sessionLabel = (key: string | null | undefined): string => {
  if (!key) return "";
  const s = key.replace(/[_-]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
};

export const reasonLabel = (code: string): string => REASON[code] ?? sessionLabel(code);

const windowText = (rec: PreviewRecord, day: AvailabilityDay | undefined): string => {
  const mins = rec.minutes_available;
  const src = rec.facts.find((f) => f.key === "minutes_available")?.source;
  const how = src ? SOURCE[src] ?? sessionLabel(src) : "source not stated";
  const cap = day?.gym_minutes && day.gym_minutes > mins ? `, of ${day.gym_minutes} available` : "";
  return `${mins} min${cap} (${how})`;
};

/** One row per changed day, in date order. Days the preview does not list are never rows. */
export function planChangeRows(preview: Preview, days: AvailabilityDay[]): PlanChangeRow[] {
  const byDate = new Map(days.map((d) => [d.date, d]));
  return [...preview.changed]
    .sort((a, b) => a.date.localeCompare(b.date))
    .map((c) => {
      const day = byDate.get(c.date);
      const unc: string[] = [];
      if (c.provisional) unc.push("provisional: the day is not confirmed, so nothing is sent");
      for (const u of c.proposed.unknowns) unc.push(UNKNOWN[u] ?? `${sessionLabel(u)} unknown`);
      if (preview.schedule_status && preview.schedule_status !== "ready") unc.push(`schedule is ${preview.schedule_status}`);
      return {
        date: c.date,
        weekday: day?.weekday ?? new Date(`${c.date}T12:00:00Z`).toLocaleDateString("en-US", { weekday: "long", timeZone: "UTC" }),
        current: c.was ? sessionLabel(c.was) : "No accepted plan",
        hasCurrent: !!c.was,
        proposed: sessionLabel(c.proposed.session_day) || "No legal session",
        kind: c.was ? "swap" : "new",
        window: windowText(c.proposed, day),
        why: [...c.reasons, ...c.proposed.reasons.map((r) => reasonLabel(r.code))],
        uncertainty: unc,
        label: "Proposal · not saved",
      };
    });
}

/** The one sentence above the rows: counts only, no verdict. */
export function summary(preview: Preview): string {
  const n = preview.changed.length;
  const same = preview.unchanged;
  if (n === 0) return same > 0 ? `No change proposed. ${same} day${same === 1 ? "" : "s"} already match the schedule.` : "No sessions are proposed for this week.";
  const tail = same > 0 ? `; ${same} other day${same === 1 ? " already matches" : "s already match"}` : "";
  return `${n} day${n === 1 ? "" : "s"} would change${tail}. Nothing is saved or sent.`;
}
