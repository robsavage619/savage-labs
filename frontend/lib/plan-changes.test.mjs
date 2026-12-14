import assert from "node:assert/strict";
import test from "node:test";
import { planChangeRows, reasonLabel, sessionLabel, summary } from "./plan-changes.ts";

const rec = (over = {}) => ({
  session_day: "upper_push", minutes_available: 45, status: "eligible",
  reasons: [{ code: "time_window", fact_ids: ["f1"] }],
  facts: [{ id: "f1", key: "minutes_available", value: 45, source: "confirmed_availability", unit: "min" }],
  unknowns: [], ...over,
});
const preview = (changed, over = {}) => ({ proposal: true, shadow: true, read_only: true, schedule_status: "ready", changed, unchanged: 2, ...over });
const days = [{ date: "2026-12-15", weekday: "Tuesday", is_today: false, gym_minutes: 60, court_minutes: null, court_priority: null, locked: false }];

test("a changed day shows current, proposed, window, why and the not-saved label", () => {
  const [r] = planChangeRows(preview([{ date: "2026-12-15", was: "lower_squat", proposed: rec(), reasons: ["slot is confirmed"], provisional: false }]), days);
  assert.equal(r.current, "Lower squat");
  assert.equal(r.proposed, "Upper push");
  assert.equal(r.kind, "swap");
  assert.equal(r.window, "45 min, of 60 available (from the gym time you entered)");
  assert.deepEqual(r.why, ["slot is confirmed", reasonLabel("time_window")]);
  assert.equal(r.label, "Proposal · not saved");
});

test("a day with no accepted plan is new, never a swap", () => {
  const [r] = planChangeRows(preview([{ date: "2026-12-15", was: null, proposed: rec(), reasons: [], provisional: false }]), days);
  assert.equal(r.kind, "new");
  assert.equal(r.current, "No accepted plan");
  assert.equal(r.hasCurrent, false);
});

test("uncertainty is listed: provisional, unknown gym time, non-ready schedule", () => {
  const [r] = planChangeRows(preview([{ date: "2026-12-15", was: null, proposed: rec({ unknowns: ["gym_time"], facts: [] }), reasons: [], provisional: true }], { schedule_status: "shadow" }), days);
  assert.equal(r.uncertainty.length, 3);
  assert.match(r.uncertainty[0], /nothing is sent/);
  assert.match(r.window, /source not stated/);
});

test("rows keep date order, and unlisted days never become rows", () => {
  const mk = (date) => ({ date, was: "a", proposed: rec(), reasons: [], provisional: false });
  const rows = planChangeRows(preview([mk("2026-12-17"), mk("2026-12-15")]), days);
  assert.deepEqual(rows.map((r) => r.date), ["2026-12-15", "2026-12-17"]);
  assert.equal(rows[1].weekday, "Thursday");
});

test("a session the planner could not name is not invented", () => {
  const [r] = planChangeRows(preview([{ date: "2026-12-15", was: "x", proposed: rec({ session_day: null }), reasons: [], provisional: false }]), days);
  assert.equal(r.proposed, "No legal session");
});

test("summary states counts only", () => {
  assert.equal(summary(preview([], { unchanged: 3 })), "No change proposed. 3 days already match the schedule.");
  assert.equal(summary(preview([], { unchanged: 0 })), "No sessions are proposed for this week.");
  const one = { date: "2026-12-15", was: null, proposed: rec(), reasons: [], provisional: false };
  assert.equal(summary(preview([one], { unchanged: 1 })), "1 day would change; 1 other day already matches. Nothing is saved or sent.");
  assert.equal(sessionLabel("a_b-c"), "A b c");
});

test("an unreviewed rule's evidence is listed in plain words", () => {
  const [r] = planChangeRows(preview([{ date: "2026-12-15", was: null, proposed: rec({ unknowns: ["evidence_unverified"], facts: [] }), reasons: [], provisional: false }]), days);
  assert.ok(r.uncertainty.some((u) => u.includes("has not been reviewed")));
});
