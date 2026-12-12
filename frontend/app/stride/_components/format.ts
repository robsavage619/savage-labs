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

function offsetMs(utc: number, tz: string): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: tz, hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric",
  }).formatToParts(new Date(utc));
  const n = (t: string) => Number(parts.find((p) => p.type === t)?.value);
  return Date.UTC(n("year"), n("month") - 1, n("day"), n("hour"), n("minute"), n("second")) - Math.floor(utc / 1000) * 1000;
}

/** Wall time typed in a ``datetime-local`` field, read in ``tz``, as a UTC ISO instant. */
export function zonedIso(local: string, tz: string): string | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/.exec(local);
  if (!m) return null;
  const [y, mo, d, h, mi] = m.slice(1).map(Number);
  const wall = Date.UTC(y, mo - 1, d, h, mi);
  let guess = wall;
  for (let i = 0; i < 2; i++) guess = wall - offsetMs(guess, tz);
  return new Date(guess).toISOString();
}

/** An instant as ``YYYY-MM-DDTHH:mm`` wall time in ``tz``, for a ``datetime-local`` field. */
export function toLocalInput(iso: string, tz: string): string {
  const wall = new Date(new Date(iso).getTime() + offsetMs(new Date(iso).getTime(), tz));
  return wall.toISOString().slice(0, 16);
}
