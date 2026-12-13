import assert from "node:assert/strict";
import test from "node:test";
import { toImperial } from "./imperial.ts";

const base = { prior_mean: 1, prior_sd: 2, post_mean: 0.5, post_sd: 1, scale: 4 };

test("metric effects convert by factor with no temperature offset", () => {
  const f = toImperial({ ...base, unit: "°C" });
  assert.equal(f.unit, "°F");
  assert.equal(f.post_mean, 0.9);
  assert.equal(f.scale, 7.2);
  assert.equal(toImperial({ ...base, unit: "kg" }).unit, "lb");
  assert.ok(Math.abs(toImperial({ ...base, unit: "kg" }).post_mean - 1.10231) < 1e-9);
  assert.equal(toImperial({ ...base, unit: "m/s" }).unit, "mph");
});

test("units without a metric form, and missing units, pass through untouched", () => {
  const same = { ...base, unit: "ms" };
  assert.equal(toImperial(same), same);
  const none = { ...base, unit: null };
  assert.equal(toImperial(none), none);
});
