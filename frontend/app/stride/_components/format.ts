import type { ActionView, Deadline, TodayState } from "@/lib/stride-api";

const fix = (s: string) => s.replace(/[  ]/g, " ");

export function clock(iso: string, tz: string): string {
  return fix(new Intl.DateTimeFormat("en-US", { hour: "numeric", minute: "2-digit", timeZone: tz }).format(new Date(iso)));
}

/** ``Tue, Dec 15 · 9:12 AM PT`` from the state's own instant and zone. */
export function stamp(state: TodayState): string {
  const d = new Date(state.as_of);
  const day = new Intl.DateTimeFormat("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: state.timezone }).format(d);
  const zone = new Intl.DateTimeFormat("en-US", { timeZoneName: "shortGeneric", timeZone: state.timezone })
    .formatToParts(d).find((p) => p.type === "timeZoneName")?.value ?? "";
  return `${day} · ${clock(state.as_of, state.timezone)} ${zone}`.trim();
}

export const minutesBetween = (a: string, b: string): number => Math.round((new Date(b).getTime() - new Date(a).getTime()) / 60000);

export function dueText(d: Deadline): string | null {
  if (d.kind === "none") return null;
  if (d.overdue && d.kind === "instant") return `Overdue · ${d.label ?? ""}`.trim();
  if (d.overdue) return `Overdue · ${d.label ?? ""}`.trim();
  return d.label;
}

export const sourcesOf = (a: ActionView): string[] => [...new Set(a.why.claims.map((c) => c.source))];

export function titleLookup(s: TodayState): Map<string, string> {
  const m = new Map<string, string>();
  for (const a of [s.primary, ...s.secondary, ...s.more]) if (a) m.set(a.id, a.title);
  for (const p of [...s.promises.confirmed, ...s.promises.completed]) m.set(p.action_id, p.title);
  for (const p of s.promises.suggestions) m.set(p.action_id, p.title);
  for (const p of s.deferred) m.set(p.action_id, p.title);
  return m;
}

/** Every open request on the page, promises excluded (they live in My promises). */
export const requestsOf = (s: TodayState): ActionView[] =>
  [s.primary, ...s.secondary, ...s.more].filter((a): a is ActionView => !!a && !a.is_promise);
