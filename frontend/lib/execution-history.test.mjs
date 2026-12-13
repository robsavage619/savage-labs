import assert from "node:assert/strict";
import test from "node:test";
import { countsText, flagText, sentence, widest, widths } from "./execution-history.ts";

const pos = (o) => ({ position: 1, movement: "bench", movements: ["bench"], planned: 3, eligible: 3, performed: 3, substituted: 0, omitted: 0, unknown: 0, descriptive_only: false, flag: null, question_id: null, dates: [], ...o });
const report = (positions) => ({ as_of: "2026-12-12", status: "descriptive", reasons: [], counts: { raw: 0, eligible: 0, excluded_by_reason: {}, missing: {} }, data: { weeks: 8, from: "", to: "", positions, unplanned_movements: 0, min_verified: 3, method: "" } });

test("counts text names every bucket and the eligible denominator", () => {
  assert.equal(countsText(pos({ planned: 4, eligible: 3, performed: 1, omitted: 2, unknown: 1 })), "3 known of 4 planned: 1 performed, 0 substituted, 2 not done, 1 unknown");
});

test("a slot with few observations is never called a pattern", () => {
  const p = pos({ eligible: 2, planned: 2, omitted: 2, performed: 0, descriptive_only: true });
  assert.equal(flagText(p), "n = 2: too few to read as a pattern.");
  assert.match(sentence(report([p])), /descriptive only/);
  assert.doesNotMatch(sentence(report([p])), /failure|fail/i);
});

test("a flag reads as repeated change with its own counts, nothing stronger", () => {
  const p = pos({ movement: "hack squat", omitted: 2, performed: 1, flag: { kind: "repeated_change", movement: "hack squat", changed: 2, of: 3 } });
  assert.equal(flagText(p), "Hack squat changed in 2 of its last 3 verified prescriptions.");
  assert.equal(sentence(report([pos(), pos({ position: 2, movement: "hack squat", omitted: 2, performed: 1 })])), "Position 2 (Hack squat) was changed in 2 of 3 verified sessions; 1 was done as planned.");
});

test("bars share one scale and unknown stays its own width", () => {
  const a = pos({ planned: 4, eligible: 3, performed: 3, unknown: 1 });
  const b = pos({ planned: 2, eligible: 2, performed: 2 });
  assert.equal(widest([a, b]), 4);
  assert.deepEqual(widths(a, 4), { performed: 75, substituted: 0, omitted: 0, unknown: 25 });
  assert.equal(widths(b, 4).performed, 50);
});

test("empty and all-as-planned reports say so", () => {
  assert.match(sentence(report([])), /nothing to compare/);
  assert.match(sentence(report([pos()])), /done as planned/);
});
