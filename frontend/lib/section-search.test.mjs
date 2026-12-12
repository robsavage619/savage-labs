import assert from "node:assert/strict";
import test from "node:test";
import { SECTIONS, SURFACES } from "./sections.ts";
import { searchSections } from "./section-search.ts";

const search = (q) => searchSections(q, SECTIONS, SURFACES);
const top = (q) => search(q)[0]?.items[0]?.id;

test("Enter prefers the most relevant surface and preserves the empty menu", () => {
  assert.deepEqual(search(" ").map((g) => g.surface.id), SURFACES.map((s) => s.id));
  for (const section of SECTIONS) assert.equal(top(section.label), section.id, section.label);
  assert.equal(top("HRV"), "hrv");
  assert.equal(top("Lab trials"), "trials");
  assert.equal(top("training   strength"), "lifts");
  assert.equal(top("zone-2"), "aerobic-base");
  assert.equal(top("VO₂"), top("vo2"));
  assert.equal(top("zzzzzzzz"), undefined);
});
