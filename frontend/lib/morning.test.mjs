import assert from "node:assert/strict";
import test from "node:test";
import { energyTap, kgToLbs, lbsToKg, weighDays } from "./morning.ts";

test("a tenth of a pound survives the round trip through kg", () => {
  for (const s of ["180.1", "199.9", "200.0", "150.3"]) assert.equal(kgToLbs(lbsToKg(s)), s);
  assert.equal(kgToLbs(lbsToKg("180,4")), "180.4");
});

test("unusable weight text is rejected, not coerced", () => {
  for (const s of ["", "  ", "0", "-180", "18o", "180.1.2", "1e3"]) assert.equal(lbsToKg(s), null);
});

test("missed weigh-in days stay empty across a year boundary", () => {
  const d = weighDays([{ date: "2026-12-30", lbs: 180 }, { date: "2026-01-01", lbs: 170 }], "2027-01-02", 5);
  assert.deepEqual(d.map((x) => x.date), ["2026-12-29", "2026-12-30", "2026-12-31", "2027-01-01", "2027-01-02"]);
  assert.deepEqual(d.map((x) => x.lbs), [null, 180, null, null, null]);
});

test("every rating maps to one tap, and no rating maps to none", () => {
  assert.equal(energyTap(null), null);
  assert.deepEqual([1, 2, 3, 6, 7, 10].map((v) => energyTap(v).label), ["Drained", "Drained", "Low", "OK", "Good", "Charged"]);
});
