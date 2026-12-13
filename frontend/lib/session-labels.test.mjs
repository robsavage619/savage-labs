import assert from "node:assert/strict";
import test from "node:test";
import { currentLift, loadRead, restHint, roleOf } from "./session-labels.ts";

test("a changed machine or moved session never draws a performance arrow", () => {
  assert.deepEqual(loadRead(100, 60, { differentMachine: true }), { kind: "context", label: "Different machine", arrow: null });
  assert.deepEqual(loadRead(100, 60, { movedEarlier: true }), { kind: "context", label: "Moved earlier", arrow: null });
  assert.equal(loadRead(100, 105).arrow, "↑");
  assert.equal(loadRead(100, 95).label, "-5 lb");
  assert.equal(loadRead(100, 100).arrow, null);
  assert.equal(loadRead(null, 100).kind, "none");
});

test("study beats priority beats optional, and unknown lifts stay unlabeled", () => {
  const d = { protected: ["Bench Press"], optional: ["Bench Press", "Curl"], facts: [{ key: "active_trial", value: "bench press" }] };
  assert.equal(roleOf("Bench Press", d), "study");
  assert.equal(roleOf("Bench Press", { ...d, facts: [] }), "priority");
  assert.equal(roleOf("Curl", d), "optional");
  assert.equal(roleOf("Row", d), null);
  assert.equal(roleOf("Row", null), null);
});

test("current lift is the first with sets left; sets left and set number follow the log", () => {
  const lifts = [
    { name: "A", sets: 3, reps: "5", rpe_target: 8 },
    { name: "B", sets: 2, reps: "10", rpe_target: 7 },
  ];
  assert.equal(currentLift(lifts)?.setsLeft, 3);
  const mid = currentLift(lifts, { A: 2 });
  assert.equal(mid?.setNumber, 3);
  assert.equal(mid?.remainingLifts, 1);
  assert.equal(currentLift(lifts, { A: 3 })?.lift.name, "B");
  assert.equal(currentLift(lifts, { A: 3, B: 2 }), null);
  assert.equal(restHint(90), "1:30");
  assert.equal(restHint(45), "45s");
});
