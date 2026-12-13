/** Wording for the session sheet and gym view. Pure, so the context-vs-performance rule is testable. */

export type Role = "priority" | "optional" | "study" | null;
export type Context = { differentMachine?: boolean; movedEarlier?: boolean };
export type LoadRead =
  | { kind: "context"; label: "Different machine" | "Moved earlier"; arrow: null }
  | { kind: "up" | "down" | "same" | "none"; label: string; arrow: "↑" | "↓" | null };

export interface DecisionLike {
  protected?: string[];
  optional?: string[];
  facts?: { key: string; value: unknown }[];
}

const key = (s: string) => s.trim().toLowerCase();

/** Study wins over Priority, Priority over Optional: a lift held for a study is never "optional". */
export function roleOf(name: string, d: DecisionLike | null | undefined): Role {
  if (!d) return null;
  const n = key(name);
  if (d.facts?.some((f) => f.key === "active_trial" && key(String(f.value)) === n)) return "study";
  if (d.protected?.some((p) => key(p) === n)) return "priority";
  if (d.optional?.some((p) => key(p) === n)) return "optional";
  return null;
}

export const ROLE_LABEL: Record<Exclude<Role, null>, string> = { priority: "Priority", optional: "Optional", study: "Study" };

/** A different machine or a moved session changes the baseline, so no arrow is drawn against the old number. */
export function loadRead(prev: number | null | undefined, now: number | null | undefined, ctx: Context = {}): LoadRead {
  if (ctx.differentMachine) return { kind: "context", label: "Different machine", arrow: null };
  if (ctx.movedEarlier) return { kind: "context", label: "Moved earlier", arrow: null };
  if (prev == null || now == null) return { kind: "none", label: "No earlier load", arrow: null };
  const d = Math.round((now - prev) * 10) / 10;
  if (d > 0) return { kind: "up", label: `+${d} lb`, arrow: "↑" };
  if (d < 0) return { kind: "down", label: `${d} lb`, arrow: "↓" };
  return { kind: "same", label: "Same load", arrow: null };
}

export interface GymLift { name: string; sets: number; reps: string; weight_lbs?: number | null; rpe_target: number; rest_seconds?: number }

/** First lift in plan order with sets left. `done` maps lift name to logged sets; a name missing from it has none. */
export function currentLift(lifts: GymLift[], done: Record<string, number> = {}) {
  const left = (l: GymLift) => Math.max(0, l.sets - (done[l.name] ?? 0));
  const i = lifts.findIndex((l) => left(l) > 0);
  if (i < 0) return null;
  const l = lifts[i];
  return { lift: l, index: i, setsLeft: left(l), setNumber: l.sets - left(l) + 1, remainingLifts: lifts.slice(i + 1).filter((x) => left(x) > 0).length };
}

export const restHint = (s?: number) => (s ? (s >= 60 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : `${s}s`) : "rest as needed");

/** Server context flags (`machine_changed`, `moved_earlier`) as the label helpers' `Context`; absent stays absent. */
export function contextFromServer(c: { machine_changed?: boolean; moved_earlier?: boolean } | undefined): Context | undefined {
  if (!c) return undefined;
  return { differentMachine: c.machine_changed === true, movedEarlier: c.moved_earlier === true };
}
