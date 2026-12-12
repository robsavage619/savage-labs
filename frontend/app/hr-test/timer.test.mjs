import assert from "node:assert/strict";
import test from "node:test";
import { READS, testClock } from "./timer.ts";

test("the fixed-load clock cues all four readings and stops even after a late resume", () => {
  const start = 1_000_000;
  const at = (seconds) => testClock(start, start + seconds * 1000);
  assert.equal(testClock(0, start).running, false);
  assert.equal(at(299).time, "4:59");
  assert.equal(at(300).time, "0:00");
  assert.deepEqual(READS, ["5:15", "5:30", "5:45", "6:00"]);
  for (const [i, label] of READS.entries()) {
    const reading = at(615 + i * 15);
    assert.equal(reading.time, label);
    assert.ok(reading.phase.includes(label));
    assert.equal(reading.running, i < 3);
  }
  assert.equal(at(659).running, true);
  assert.deepEqual(at(86_400), at(660));
});
