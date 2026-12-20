import assert from "node:assert/strict";
import { test } from "node:test";
import { reviewerState } from "../lib/lab-health.ts";

const now = Date.parse("2026-12-20T20:00:00Z");
const hoursAgo = (h) => new Date(now - h * 3600e3).toISOString();

test("an empty queue is idle however long the last review was ago", () => {
  assert.equal(reviewerState([], now, 100), "idle");
});
test("a recent pending item is waiting, not overdue", () => {
  assert.equal(reviewerState([hoursAgo(5)], now, 100), "waiting");
});
test("an item pending past the limit is overdue, judged by the oldest", () => {
  assert.equal(reviewerState([hoursAgo(5), hoursAgo(101)], now, 100), "overdue");
});
