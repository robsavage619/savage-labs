// Pure helpers for "Where the plan changes": labels, bar widths and the one sentence.
// The server computes eligibility and denominators; nothing here re-derives them.

export interface XhDate { date: string; revision: number; movement: string; state: string }
export interface XhPosition {
  position: number; movement: string; movements: string[];
  planned: number; eligible: number; performed: number; substituted: number; omitted: number; unknown: number;
  descriptive_only: boolean;
  flag: null | { kind: "repeated_change"; movement: string; changed: number; of: number };
  question_id: string | null; dates: XhDate[];
}
export interface XhReport {
  as_of: string; status: string; reasons: string[];
  counts: { raw: number; eligible: number; excluded_by_reason: Record<string, number>; missing: Record<string, number> };
  data: { weeks: number; from: string; to: string; positions: XhPosition[]; unplanned_movements: number; min_verified: number; method: string };
}

export const SEGMENTS = ["performed", "substituted", "omitted", "unknown"] as const;
export type Segment = (typeof SEGMENTS)[number];

const STATE: Record<string, string> = {
  completed: "completed", attempted: "partly done", performed: "performed", substituted: "substituted",
  unavailable: "equipment unavailable", omitted: "not done", deliberately_skipped: "skipped on purpose",
  unknown: "unknown", no_session: "no session logged",
};
export const stateLabel = (s: string): string => STATE[s] ?? s.replace(/_/g, " ");

export const movementLabel = (m: string): string => m.charAt(0).toUpperCase() + m.slice(1);

/** Segment widths as percent of the widest position, so every bar shares one scale. */
export function widths(p: XhPosition, widest: number): Record<Segment, number> {
  const w = Math.max(widest, 1);
  return Object.fromEntries(SEGMENTS.map((k) => [k, (p[k] / w) * 100])) as Record<Segment, number>;
}

export const widest = (ps: XhPosition[]): number => ps.reduce((m, p) => Math.max(m, p.planned), 0);

/** Counts in words, with the eligible denominator and every bucket, zero or not. */
export function countsText(p: XhPosition): string {
  return `${p.eligible} known of ${p.planned} planned: ${p.performed} performed, ${p.substituted} substituted, ${p.omitted} not done, ${p.unknown} unknown`;
}

export function flagText(p: XhPosition): string | null {
  if (p.flag) return `${movementLabel(p.flag.movement)} changed in ${p.flag.changed} of its last ${p.flag.of} verified prescriptions.`;
  if (p.descriptive_only) return `n = ${p.eligible}: too few to read as a pattern.`;
  return null;
}

/** One direct sentence: the position with the most changes among those with enough n, else a plain no-pattern line. */
export function sentence(r: XhReport): string {
  const ps = r.data.positions;
  if (ps.length === 0) return "No delivered plan has a known outcome yet, so there is nothing to compare.";
  const enough = ps.filter((p) => !p.descriptive_only);
  if (enough.length === 0) return `No position has ${r.data.min_verified} verified sessions yet; the counts below are descriptive only.`;
  const top = [...enough].sort((a, b) => b.substituted + b.omitted - (a.substituted + a.omitted) || a.position - b.position)[0];
  const changed = top.substituted + top.omitted;
  if (changed === 0) return `Every position with ${r.data.min_verified} or more verified sessions was done as planned in the last ${r.data.weeks} weeks.`;
  return `Position ${top.position} (${movementLabel(top.movement)}) was changed in ${changed} of ${top.eligible} verified sessions; ${top.performed} ${top.performed === 1 ? "was" : "were"} done as planned.`;
}
