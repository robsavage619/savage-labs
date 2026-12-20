import assert from "node:assert/strict";
import { test } from "node:test";
import { trainingCall } from "../lib/readiness.ts";

const state = (over = {}, gates = {}) => ({
  readiness: { score: 54, tier: "yellow" },
  gates: { max_intensity: "high", deload_required: false, deload_reason: null, reasons: [], ...gates },
  ...over,
});
const plan = (intensity, extra = {}) => ({
  source: "claude_code",
  recommendation: { intensity },
  ...extra,
});

test("yellow readiness with a validated high-intensity plan reads as that plan", () => {
  const c = trainingCall(state(), plan("high"));
  assert.equal(c.label, "High intensity");
  assert.equal(c.status, "plan");
  assert.match(c.detail, /Readiness 54 · Yellow/);
  assert.match(c.detail, /No added restriction/);
});

test("green readiness cannot lift a low-intensity gate: plan above ceiling is re-checked", () => {
  const c = trainingCall(state({ readiness: { score: 90, tier: "green" } }, { max_intensity: "low" }), plan("high"));
  assert.equal(c.status, "revalidate");
  assert.equal(c.label, "Re-check plan");
});

test("rest gate", () => {
  const c = trainingCall(state({}, { max_intensity: "rest", reasons: ["illness flag"] }), plan("rest"));
  assert.equal(c.label, "Rest & restore");
  assert.equal(c.tone, "negative");
});

test("required deload caps a moderate plan", () => {
  const c = trainingCall(state({}, { deload_required: true }), plan("moderate"));
  assert.equal(c.status, "revalidate");
});

test("no plan falls back to the readiness verdict", () => {
  const c = trainingCall(state(), undefined);
  assert.equal(c.status, "no_plan");
  assert.equal(c.label, "Moderate");
});

test("historical, provisional and fallback plans never set the headline", () => {
  for (const extra of [{ historical: true }, { _carried_from: "2026-12-19" }, { provisional: true }, { validated: false }, { source: "fallback" }]) {
    assert.equal(trainingCall(state(), plan("high", extra)).status, "not_today");
  }
});

test("completed workout", () => {
  const c = trainingCall(state(), plan("high", { execution: { executed: true } }));
  assert.equal(c.status, "done");
});
