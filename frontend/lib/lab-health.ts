export type ReviewerState = "idle" | "waiting" | "overdue";

/**
 * The methodologist only acts when something is waiting, so silence is not a
 * fault. It is overdue only when an item has sat unreviewed past `maxAgeH`.
 */
export function reviewerState(pendingSince: readonly string[], now: number, maxAgeH: number): ReviewerState {
  if (pendingSince.length === 0) return "idle";
  const oldest = Math.min(...pendingSince.map((t) => new Date(t).getTime()));
  return now - oldest > maxAgeH * 3600e3 ? "overdue" : "waiting";
}
